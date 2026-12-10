"""API direktori tautan publik."""

from collections import defaultdict
import json

from flask import jsonify, request
from sqlalchemy import func, or_, select
from sqlalchemy.orm import aliased

from ...models import DirectoryLink, LinkCategory
from ..common import APIError, escape_like, get_session
from ..shortlink_helpers import SHORTLINK_ALIAS_PATTERN
from . import public_blueprint


@public_blueprint.get("/link-directory")
def get_public_link_directory():
    """Return active links grouped by their two-level public topic hierarchy."""
    category_value = request.args.get("category_id", "")
    topic_value = request.args.get("topic_id", "")
    alias_value = request.args.get("alias", "")
    search = request.args.get("q", "").strip()
    if alias_value and (category_value or topic_value):
        raise APIError(400, "Alias tidak dapat digabungkan dengan category_id atau topic_id.")
    if alias_value and not SHORTLINK_ALIAS_PATTERN.fullmatch(alias_value):
        raise APIError(400, "Parameter alias tidak valid.")
    try:
        limit = int(request.args.get("limit", "50"))
        offset = int(request.args.get("offset", "0"))
    except ValueError as error:
        raise APIError(400, "Limit dan offset harus berupa bilangan bulat.") from error
    if not 1 <= limit <= 100 or offset < 0:
        raise APIError(400, "Limit harus 1–100 dan offset tidak boleh negatif.")
    with get_session() as session:
        summary_parent = aliased(LinkCategory)
        summary = {
            "main_topics": session.scalar(
                select(func.count())
                .select_from(LinkCategory)
                .where(LinkCategory.parent_id.is_(None), LinkCategory.is_active.is_(True))
            )
            or 0,
            "detail_topics": session.scalar(
                select(func.count())
                .select_from(LinkCategory)
                .join(summary_parent, LinkCategory.parent_id == summary_parent.id)
                .where(LinkCategory.is_active.is_(True), summary_parent.is_active.is_(True))
            )
            or 0,
            "links": session.scalar(
                select(func.count())
                .select_from(DirectoryLink)
                .join(LinkCategory, DirectoryLink.category_id == LinkCategory.id)
                .outerjoin(summary_parent, LinkCategory.parent_id == summary_parent.id)
                .where(
                    DirectoryLink.is_active.is_(True),
                    LinkCategory.is_active.is_(True),
                    or_(LinkCategory.parent_id.is_(None), summary_parent.is_active.is_(True)),
                )
            )
            or 0,
        }
        if alias_value:
            category = session.scalar(
                select(LinkCategory).where(LinkCategory.custom_alias == alias_value)
            )
            if (
                category is None
                or not category.is_active
                or (
                    category.parent_id is not None
                    and (category.parent is None or not category.parent.is_active)
                )
            ):
                raise APIError(404, "Topik tidak ditemukan.")
            if category.parent_id is None:
                topic_value = str(category.id)
            else:
                category_value = str(category.id)
        if category_value:
            if not category_value.isdecimal():
                raise APIError(400, "Parameter category_id tidak valid.")
            category = session.get(LinkCategory, int(category_value))
            if (
                category is None
                or category.parent_id is None
                or not category.is_active
                or category.parent is None
                or not category.parent.is_active
            ):
                raise APIError(404, "Topik rincian tidak ditemukan.")
            statement = select(DirectoryLink).where(
                DirectoryLink.category_id == category.id,
                DirectoryLink.is_active.is_(True),
            )
            if search:
                pattern = f"%{escape_like(search)}%"
                statement = statement.where(
                    or_(
                        DirectoryLink.title.ilike(pattern, escape="\\"),
                        DirectoryLink.description.ilike(pattern, escape="\\"),
                        DirectoryLink.tags.ilike(pattern, escape="\\"),
                    )
                )
            total = session.scalar(
                select(func.count()).select_from(statement.order_by(None).subquery())
            ) or 0
            links = session.scalars(
                statement.order_by(DirectoryLink.published_at.desc(), DirectoryLink.id.desc())
                .limit(limit)
                .offset(offset)
            ).all()
            return jsonify(
                {
                    "category": {
                        "id": category.id,
                        "name": category.name,
                        "description": category.description,
                        "parent_id": category.parent_id,
                        "custom_alias": category.custom_alias,
                        "parent": {
                            "id": category.parent.id,
                            "name": category.parent.name,
                            "custom_alias": category.parent.custom_alias,
                        },
                    },
                    "links": [
                        {
                            "id": link.id,
                            "title": link.title,
                            "url": link.url,
                            "description": link.description,
                            "image_url": link.image_url,
                            "icon": link.icon,
                            "tags": json.loads(link.tags),
                            "published_at": link.published_at.isoformat(sep=" "),
                        }
                        for link in links
                    ],
                    "total": total,
                    "limit": limit,
                    "offset": offset,
                    "summary": summary,
                }
            )

        if search:
            root_category = aliased(LinkCategory)
            statement = (
                select(DirectoryLink, LinkCategory, root_category)
                .join(LinkCategory, DirectoryLink.category_id == LinkCategory.id)
                .outerjoin(root_category, root_category.id == LinkCategory.parent_id)
                .where(
                    DirectoryLink.is_active.is_(True),
                    LinkCategory.is_active.is_(True),
                    or_(LinkCategory.parent_id.is_(None), root_category.is_active.is_(True)),
                )
            )
            selected_topic = None
            if topic_value:
                if not topic_value.isdecimal():
                    raise APIError(400, "Parameter topic_id tidak valid.")
                selected_topic = session.get(LinkCategory, int(topic_value))
                if (
                    selected_topic is None
                    or selected_topic.parent_id is not None
                    or not selected_topic.is_active
                ):
                    raise APIError(404, "Topik utama tidak ditemukan.")
                statement = statement.where(
                    or_(
                        LinkCategory.id == selected_topic.id,
                        LinkCategory.parent_id == selected_topic.id,
                    )
                )
            pattern = f"%{escape_like(search)}%"
            statement = statement.where(
                or_(
                    DirectoryLink.title.ilike(pattern, escape="\\"),
                    DirectoryLink.description.ilike(pattern, escape="\\"),
                    DirectoryLink.tags.ilike(pattern, escape="\\"),
                    LinkCategory.name.ilike(pattern, escape="\\"),
                    LinkCategory.description.ilike(pattern, escape="\\"),
                    root_category.name.ilike(pattern, escape="\\"),
                    root_category.description.ilike(pattern, escape="\\"),
                )
            )
            total = session.scalar(
                select(func.count()).select_from(statement.order_by(None).subquery())
            ) or 0
            matches = session.execute(
                statement.order_by(
                    DirectoryLink.published_at.desc(), DirectoryLink.id.desc()
                )
                .limit(limit)
                .offset(offset)
            ).all()
            return jsonify(
                {
                    "query": search,
                    "links": [
                        {
                            "id": link.id,
                            "title": link.title,
                            "url": link.url,
                            "description": link.description,
                            "image_url": link.image_url,
                            "icon": link.icon,
                            "tags": json.loads(link.tags),
                            "published_at": link.published_at.isoformat(sep=" "),
                            "category": {
                                "id": category.id,
                                "name": category.name,
                                "custom_alias": category.custom_alias,
                            },
                            "topic": {
                                "id": (root or category).id,
                                "name": (root or category).name,
                                "custom_alias": (root or category).custom_alias,
                            },
                        }
                        for link, category, root in matches
                    ],
                    "total": total,
                    "limit": limit,
                    "offset": offset,
                    "summary": summary,
                    **(
                        {
                            "selected_topic": {
                                "id": selected_topic.id,
                                "name": selected_topic.name,
                                "custom_alias": selected_topic.custom_alias,
                            }
                        }
                        if selected_topic is not None
                        else {}
                    ),
                }
            )

        if topic_value:
            if not topic_value.isdecimal():
                raise APIError(400, "Parameter topic_id tidak valid.")
            topic = session.get(LinkCategory, int(topic_value))
            if topic is None or topic.parent_id is not None or not topic.is_active:
                raise APIError(404, "Topik utama tidak ditemukan.")

        root_statement = select(LinkCategory).where(
            LinkCategory.parent_id.is_(None), LinkCategory.is_active.is_(True)
        )
        if topic_value:
            root_statement = root_statement.where(LinkCategory.id == int(topic_value))
        root_categories = session.scalars(
            root_statement.order_by(LinkCategory.created_at.desc(), LinkCategory.id.desc())
        ).all()
        root_ids = [category.id for category in root_categories]
        child_categories = (
            session.scalars(
                select(LinkCategory)
                .where(LinkCategory.parent_id.in_(root_ids), LinkCategory.is_active.is_(True))
                .order_by(LinkCategory.created_at.desc(), LinkCategory.id.desc())
            ).all()
            if root_ids
            else []
        )
        children_by_root: dict[int, list[LinkCategory]] = defaultdict(list)
        for child in child_categories:
            if topic_value or len(children_by_root[child.parent_id]) < 5:
                children_by_root[child.parent_id].append(child)
        child_ids = [
            child.id for children in children_by_root.values() for child in children
        ]
        latest_links_by_category: dict[int, list[DirectoryLink]] = defaultdict(list)
        if child_ids:
            ranked_links = (
                select(
                    DirectoryLink.id.label("id"),
                    func.row_number()
                    .over(
                        partition_by=DirectoryLink.category_id,
                        order_by=(DirectoryLink.published_at.desc(), DirectoryLink.id.desc()),
                    )
                    .label("rank"),
                )
                .where(
                    DirectoryLink.category_id.in_(child_ids),
                    DirectoryLink.is_active.is_(True),
                )
                .subquery()
            )
            latest_links = session.execute(
                select(DirectoryLink)
                .join(ranked_links, ranked_links.c.id == DirectoryLink.id)
                .where(ranked_links.c.rank <= 3)
                .order_by(
                    DirectoryLink.category_id,
                    DirectoryLink.published_at.desc(),
                    DirectoryLink.id.desc(),
                )
            ).scalars().all()
            for link in latest_links:
                latest_links_by_category[link.category_id].append(link)
        topics = []
        for root in root_categories:
            subtopics = []
            for child in children_by_root[root.id]:
                links = latest_links_by_category[child.id]
                subtopics.append(
                    {
                        "id": child.id,
                        "name": child.name,
                        "description": child.description,
                        "custom_alias": child.custom_alias,
                        "created_at": child.created_at.isoformat(sep=" "),
                        "links": [
                            {
                                "id": link.id,
                                "title": link.title,
                                "url": link.url,
                                "description": link.description,
                                "image_url": link.image_url,
                                "icon": link.icon,
                                "tags": json.loads(link.tags),
                                "published_at": link.published_at.isoformat(sep=" "),
                            }
                            for link in links
                        ],
                    }
                )
            topics.append(
                {
                    "id": root.id,
                    "name": root.name,
                    "description": root.description,
                    "custom_alias": root.custom_alias,
                    "created_at": root.created_at.isoformat(sep=" "),
                    "subtopics": subtopics,
                }
            )
    return jsonify({"topics": topics, "summary": summary})
