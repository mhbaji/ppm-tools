"""Kelola direktori tautan dan kategorinya."""

from ..admin_helpers import _valid_name

import json
from datetime import datetime
from urllib.parse import urlsplit

from flask import jsonify, request, session as web_session
from sqlalchemy import (
    delete,
    func,
    or_,
    select,
    text,
)
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import selectinload

from ...models import Year, DirectoryLink, LinkCategory
from ..common import APIError, admin_required, get_session
from ..shortlink_helpers import SHORTLINK_ALIAS_PATTERN
from . import admin_blueprint


def _link_category_json(category: LinkCategory) -> dict:
    return {
        "id": category.id,
        "name": category.name,
        "description": category.description,
        "parent_id": category.parent_id,
        "custom_alias": category.custom_alias,
        "is_active": category.is_active,
        "created_at": category.created_at.isoformat(sep=" "),
    }


def _directory_link_json(link: DirectoryLink, admin_id: int) -> dict:
    return {
        "id": link.id,
        "category_id": link.category_id,
        "title": link.title,
        "url": link.url,
        "description": link.description,
        "image_url": link.image_url,
        "icon": link.icon,
        "tags": json.loads(link.tags),
        "is_active": link.is_active,
        "created_by": link.created_by,
        "can_edit": link.created_by == admin_id,
        "year": link.year.name if link.year else None,
        "published_at": link.published_at.isoformat(sep=" "),
        "created_at": link.created_at.isoformat(sep=" "),
        "updated_at": link.updated_at.isoformat(sep=" "),
    }


def _valid_external_url(value: object, *, optional: bool = False) -> bool:
    if optional and value in (None, ""):
        return True
    if not isinstance(value, str) or len(value) > 2048:
        return False
    try:
        parsed = urlsplit(value.strip())
        return (
            parsed.scheme in {"http", "https"}
            and bool(parsed.hostname)
            and parsed.username is None
            and parsed.password is None
        )
    except ValueError:
        return False


def _category_custom_alias(value: object) -> str:
    if not isinstance(value, str) or not SHORTLINK_ALIAS_PATTERN.fullmatch(value):
        raise APIError(
            400,
            "Alias custom wajib 3–63 karakter: huruf kecil, angka, tanda hubung, atau garis bawah.",
        )
    return value


def _link_tags(value: object) -> list[str] | None:
    if not isinstance(value, list) or len(value) > 12:
        return None
    tags = []
    for tag in value:
        if not isinstance(tag, str) or not tag.strip() or len(tag.strip()) > 30:
            return None
        if tag.strip() not in tags:
            tags.append(tag.strip())
    return tags


@admin_blueprint.get("/admin/link-categories")
@admin_required
def get_admin_link_categories():
    with get_session() as database_session:
        categories = database_session.scalars(
            select(LinkCategory).order_by(LinkCategory.created_at.desc(), LinkCategory.id.desc())
        ).all()
    return jsonify({"categories": [_link_category_json(item) for item in categories]})


@admin_blueprint.post("/admin/link-categories")
@admin_required
def create_admin_link_category():
    body = request.get_json(silent=True)
    if not isinstance(body, dict) or not _valid_name(body.get("name")):
        raise APIError(400, "Nama topik wajib diisi (maksimal 200 karakter).")
    description = body.get("description", "")
    parent_id = body.get("parent_id")
    custom_alias = _category_custom_alias(body.get("custom_alias"))
    if not isinstance(description, str) or len(description) > 1000:
        raise APIError(400, "Deskripsi topik maksimal 1000 karakter.")
    if parent_id is not None and (
        not isinstance(parent_id, int) or isinstance(parent_id, bool) or parent_id <= 0
    ):
        raise APIError(400, "Topik utama tidak valid.")
    with get_session() as database_session:
        with database_session.begin():
            parent = database_session.get(LinkCategory, parent_id) if parent_id else None
            if parent_id and (parent is None or parent.parent_id is not None):
                raise APIError(400, "Topik rincian harus berada di bawah topik utama.")
            duplicate = database_session.scalar(
                select(LinkCategory.id).where(
                    LinkCategory.parent_id == parent_id,
                    func.lower(LinkCategory.name) == body["name"].strip().lower(),
                )
            )
            if duplicate is not None:
                raise APIError(409, "Nama topik tersebut sudah tersedia.")
            duplicate_alias = database_session.scalar(
                select(LinkCategory.id).where(
                    func.lower(LinkCategory.custom_alias) == custom_alias.lower()
                )
            )
            if duplicate_alias is not None:
                raise APIError(409, "Alias custom tersebut sudah digunakan.")
            item = LinkCategory(
                name=body["name"].strip(),
                description=description.strip(),
                parent_id=parent_id,
                custom_alias=custom_alias,
            )
            database_session.add(item)
            try:
                database_session.flush()
            except IntegrityError as error:
                raise APIError(
                    409, "Nama topik atau alias custom sudah digunakan."
                ) from error
            result = _link_category_json(item)
    return jsonify({"created": True, "category": result}), 201


@admin_blueprint.patch("/admin/link-categories/<int:category_id>")
@admin_required
def update_admin_link_category(category_id: int):
    body = request.get_json(silent=True)
    if not isinstance(body, dict) or not _valid_name(body.get("name")):
        raise APIError(400, "Nama topik wajib diisi (maksimal 200 karakter).")
    if "custom_alias" not in body:
        raise APIError(400, "Alias custom wajib diisi.")
    description = body.get("description", "")
    parent_id = body.get("parent_id")
    custom_alias = _category_custom_alias(body.get("custom_alias"))
    if not isinstance(description, str) or len(description) > 1000:
        raise APIError(400, "Deskripsi topik maksimal 1000 karakter.")
    if parent_id is not None and (
        not isinstance(parent_id, int) or isinstance(parent_id, bool) or parent_id <= 0
    ):
        raise APIError(400, "Topik utama tidak valid.")
    with get_session() as database_session:
        with database_session.begin():
            item = database_session.get(LinkCategory, category_id)
            if item is None:
                raise APIError(404, "Topik tidak ditemukan.")
            parent = database_session.get(LinkCategory, parent_id) if parent_id else None
            children_exist = database_session.scalar(
                select(LinkCategory.id).where(LinkCategory.parent_id == category_id).limit(1)
            )
            if parent_id == category_id or (
                parent_id and (parent is None or parent.parent_id is not None)
            ) or (children_exist is not None and parent_id is not None):
                raise APIError(400, "Hierarki topik hanya mendukung dua tingkat.")
            if item.parent_id is not None and parent_id is None:
                has_links = database_session.scalar(
                    select(DirectoryLink.id)
                    .where(DirectoryLink.category_id == category_id)
                    .limit(1)
                )
                if has_links is not None:
                    raise APIError(
                        409,
                        "Topik rincian yang memiliki tautan tidak dapat dijadikan topik utama.",
                    )
            duplicate = database_session.scalar(
                select(LinkCategory.id).where(
                    LinkCategory.parent_id == parent_id,
                    func.lower(LinkCategory.name) == body["name"].strip().lower(),
                    LinkCategory.id != category_id,
                )
            )
            if duplicate is not None:
                raise APIError(409, "Nama topik tersebut sudah tersedia.")
            duplicate_alias = database_session.scalar(
                select(LinkCategory.id).where(
                    func.lower(LinkCategory.custom_alias) == custom_alias.lower(),
                    LinkCategory.id != category_id,
                )
            )
            if duplicate_alias is not None:
                raise APIError(409, "Alias custom tersebut sudah digunakan.")
            item.name = body["name"].strip()
            item.description = description.strip()
            item.parent_id = parent_id
            item.custom_alias = custom_alias
            try:
                database_session.flush()
            except IntegrityError as error:
                raise APIError(
                    409, "Nama topik atau alias custom sudah digunakan."
                ) from error
            result = _link_category_json(item)
    return jsonify({"updated": True, "category": result})


@admin_blueprint.patch("/admin/link-categories/<int:category_id>/status")
@admin_required
def update_admin_link_category_status(category_id: int):
    body = request.get_json(silent=True)
    is_active = body.get("is_active") if isinstance(body, dict) else None
    if not isinstance(is_active, bool):
        raise APIError(400, "Status topik harus aktif atau nonaktif.")
    with get_session() as database_session:
        with database_session.begin():
            item = database_session.get(LinkCategory, category_id)
            if item is None:
                raise APIError(404, "Topik tidak ditemukan.")
            item.is_active = is_active
    return jsonify({"updated": True, "id": category_id, "is_active": is_active})


@admin_blueprint.delete("/admin/link-categories/<int:category_id>")
@admin_required
def delete_admin_link_category(category_id: int):
    body = request.get_json(silent=True)
    confirm_contents = isinstance(body, dict) and body.get("confirm_contents") is True
    with get_session() as database_session:
        with database_session.begin():
            # Keep the ownership check and all deletes in one SQLite write transaction.
            database_session.execute(text("BEGIN IMMEDIATE"))
            item = database_session.get(LinkCategory, category_id)
            if item is None:
                raise APIError(404, "Topik tidak ditemukan.")
            category_ids = select(LinkCategory.id).where(
                or_(LinkCategory.id == category_id, LinkCategory.parent_id == category_id)
            )
            has_children = database_session.scalar(
                select(LinkCategory.id).where(LinkCategory.parent_id == category_id).limit(1)
            )
            has_links = database_session.scalar(
                select(DirectoryLink.id).where(DirectoryLink.category_id.in_(category_ids)).limit(1)
            )
            if (has_children is not None or has_links is not None) and not confirm_contents:
                raise APIError(409, "Konfirmasi diperlukan untuk menghapus topik beserta isinya.")
            other_admin_link = database_session.scalar(
                select(DirectoryLink.id).where(
                    DirectoryLink.category_id.in_(category_ids),
                    DirectoryLink.created_by != web_session["admin_user_id"],
                ).limit(1)
            )
            if other_admin_link is not None:
                raise APIError(403, "Topik tidak dapat dihapus karena berisi tautan milik admin lain.")
            database_session.execute(
                delete(DirectoryLink).where(DirectoryLink.category_id.in_(category_ids))
            )
            database_session.execute(
                delete(LinkCategory).where(LinkCategory.parent_id == category_id)
            )
            database_session.delete(item)
    return jsonify({"deleted": True, "id": category_id})


@admin_blueprint.get("/admin/links")
@admin_required
def get_admin_links():
    admin_id = web_session["admin_user_id"]
    with get_session() as database_session:
        links = database_session.scalars(
            select(DirectoryLink)
            .options(selectinload(DirectoryLink.year))
            .order_by(DirectoryLink.published_at.desc(), DirectoryLink.id.desc())
        ).all()
        result = [_directory_link_json(item, admin_id) for item in links]
    return jsonify({"links": result})


@admin_blueprint.post("/admin/links")
@admin_required
def create_admin_link():
    body = request.get_json(silent=True)
    if not isinstance(body, dict):
        raise APIError(400, "Data tautan tidak valid.")
    title = body.get("title")
    description = body.get("description", "")
    category_id = body.get("category_id")
    year_value = body.get("year")
    image_url = body.get("image_url")
    icon = body.get("icon")
    tags = _link_tags(body.get("tags", []))
    if not isinstance(title, str) or not title.strip() or len(title.strip()) > 200:
        raise APIError(400, "Judul tautan wajib diisi (maksimal 200 karakter).")
    if not _valid_external_url(body.get("url")):
        raise APIError(400, "URL tautan harus menggunakan HTTP atau HTTPS.")
    if not isinstance(description, str) or len(description) > 1000:
        raise APIError(400, "Deskripsi tautan maksimal 1000 karakter.")
    if not _valid_external_url(image_url, optional=True):
        raise APIError(400, "URL gambar harus menggunakan HTTP atau HTTPS.")
    if icon is not None and (not isinstance(icon, str) or len(icon.strip()) > 40):
        raise APIError(400, "Ikon maksimal 40 karakter.")
    if not isinstance(category_id, int) or isinstance(category_id, bool) or tags is None:
        raise APIError(400, "Kategori atau tag tautan tidak valid.")
    if not isinstance(year_value, int) or isinstance(year_value, bool):
        raise APIError(400, "Tahun tautan tidak valid.")
    with get_session() as database_session:
        with database_session.begin():
            category = database_session.get(LinkCategory, category_id)
            if category is None or category.parent_id is None:
                raise APIError(400, "Tautan harus dimasukkan ke topik rincian.")
            year = database_session.scalar(
                select(Year).where(Year.name == year_value)
            )
            if year is None:
                raise APIError(400, "Tahun tautan tidak tersedia.")
            item = DirectoryLink(
                category_id=category_id,
                year_id=year.id,
                title=title.strip(),
                url=body["url"].strip(),
                description=description.strip(),
                image_url=image_url.strip() if image_url else None,
                icon=icon.strip() if icon else None,
                tags=json.dumps(tags, ensure_ascii=False),
                created_by=web_session["admin_user_id"],
                is_active=False,
            )
            database_session.add(item)
            database_session.flush()
            result = _directory_link_json(item, web_session["admin_user_id"])
    return jsonify({"created": True, "link": result}), 201


@admin_blueprint.patch("/admin/links/<int:link_id>")
@admin_required
def update_admin_link(link_id: int):
    body = request.get_json(silent=True)
    if not isinstance(body, dict):
        raise APIError(400, "Data tautan tidak valid.")
    admin_id = web_session["admin_user_id"]
    with get_session() as database_session:
        with database_session.begin():
            item = database_session.get(DirectoryLink, link_id)
            if item is None:
                raise APIError(404, "Tautan tidak ditemukan.")
            if item.created_by != admin_id:
                raise APIError(403, "Hanya pembuat tautan yang dapat mengubah rinciannya.")
            title = body.get("title", item.title)
            url = body.get("url", item.url)
            description = body.get("description", item.description)
            image_url = body.get("image_url", item.image_url)
            icon = body.get("icon", item.icon)
            category_id = body.get("category_id", item.category_id)
            tags = _link_tags(body.get("tags", json.loads(item.tags)))
            if not isinstance(title, str) or not title.strip() or len(title.strip()) > 200:
                raise APIError(400, "Judul tautan wajib diisi (maksimal 200 karakter).")
            if not _valid_external_url(url) or not _valid_external_url(image_url, optional=True):
                raise APIError(400, "URL tautan dan gambar harus menggunakan HTTP atau HTTPS.")
            if icon is not None and (not isinstance(icon, str) or len(icon.strip()) > 40):
                raise APIError(400, "Ikon maksimal 40 karakter.")
            if not isinstance(description, str) or len(description) > 1000:
                raise APIError(400, "Deskripsi tautan maksimal 1000 karakter.")
            if not isinstance(category_id, int) or isinstance(category_id, bool) or tags is None:
                raise APIError(400, "Kategori atau tag tautan tidak valid.")
            year = item.year
            if "year" in body:
                year_value = body["year"]
                if not isinstance(year_value, int) or isinstance(year_value, bool):
                    raise APIError(400, "Tahun tautan tidak valid.")
                year = database_session.scalar(
                    select(Year).where(Year.name == year_value)
                )
                if year is None:
                    raise APIError(400, "Tahun tautan tidak tersedia.")
            category = database_session.get(LinkCategory, category_id)
            if category is None or category.parent_id is None:
                raise APIError(400, "Tautan harus dimasukkan ke topik rincian.")
            item.title = title.strip()
            item.url = url.strip()
            item.description = description.strip()
            item.image_url = image_url.strip() if image_url else None
            item.icon = icon.strip() if icon else None
            item.category_id = category_id
            item.tags = json.dumps(tags, ensure_ascii=False)
            item.year = year
            item.updated_at = datetime.now()
            item.published_at = item.updated_at
            result = _directory_link_json(item, admin_id)
    return jsonify({"updated": True, "link": result})


@admin_blueprint.patch("/admin/links/<int:link_id>/status")
@admin_required
def update_admin_link_status(link_id: int):
    body = request.get_json(silent=True)
    is_active = body.get("is_active") if isinstance(body, dict) else None
    if not isinstance(is_active, bool):
        raise APIError(400, "Status tautan harus aktif atau nonaktif.")
    with get_session() as database_session:
        with database_session.begin():
            item = database_session.get(DirectoryLink, link_id)
            if item is None:
                raise APIError(404, "Tautan tidak ditemukan.")
            item.is_active = is_active
            item.updated_at = datetime.now()
            if is_active:
                item.published_at = item.updated_at
            result = {"id": item.id, "is_active": item.is_active}
    return jsonify({"updated": True, **result})


@admin_blueprint.delete("/admin/links/<int:link_id>")
@admin_required
def delete_admin_link(link_id: int):
    admin_id = web_session["admin_user_id"]
    with get_session() as database_session:
        with database_session.begin():
            item = database_session.get(DirectoryLink, link_id)
            if item is None:
                raise APIError(404, "Tautan tidak ditemukan.")
            if item.created_by != admin_id:
                raise APIError(403, "Hanya pembuat tautan yang dapat menghapusnya.")
            database_session.delete(item)
    return jsonify({"deleted": True, "id": link_id})
