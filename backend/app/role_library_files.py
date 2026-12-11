"""Bounded portable files. Parsing never reads paths or URLs from the host."""

from io import BytesIO
import json
from pathlib import PurePosixPath
import stat
import struct
import zipfile
import zlib
from typing import Literal

from fastapi import HTTPException
from pydantic import BaseModel, ConfigDict, Field, ValidationError, model_validator, field_validator

from app.icons import normalize_icon, MAX_UPLOAD_BYTES
from app.names import validated_text
from app.role_assets import ALLOWED_ICON_KEYS
from app.role_library_schema import (
    LibraryDocument,
    LibraryRole,
    Preferences,
    Title,
    RoleKey,
    Description,
)

MIB = 1024 * 1024
MAX_JSON = MIB
MAX_ZIP = 34 * MIB
MAX_EXPANDED = 33 * MIB


class PortableIcon(BaseModel):
    model_config = ConfigDict(extra='forbid')
    kind: Literal['builtin', 'asset']
    key: RoleKey

    @model_validator(mode='after')
    def valid_builtin(self):
        if self.kind == 'builtin' and (self.key not in ALLOWED_ICON_KEYS or self.key == 'upload'):
            raise ValueError('Icon builtin không có trong registry')
        return self


class PortableRole(LibraryRole):
    icon: PortableIcon
    # Internal IDs cannot be present in a portable document, even as null.
    icon_key: str = Field(default='auto', exclude=True)
    icon_id: None = Field(default=None, exclude=True)


class Asset(BaseModel):
    model_config = ConfigDict(extra='forbid')
    key: RoleKey
    path: str = Field(max_length=160)
    content_type: Literal['image/png', 'image/jpeg', 'image/webp']

    @field_validator('path')
    @classmethod
    def valid_path_text(cls, value):
        return validated_text(value)


class PortableDocument(BaseModel):
    model_config = ConfigDict(extra='forbid')
    format: Literal['werewolf.roles']
    schema_version: Literal[1]
    name: Title
    description: Description = ''
    roles: list[dict] = Field(max_length=100)
    distribution_preferences: Preferences
    assets: list[Asset] = Field(default_factory=list, max_length=100)


def fail(message, status=422):
    raise HTTPException(status, message)


def unique_json(pairs):
    result = {}
    for key, value in pairs:
        validated_text(key)
        if key in result:
            fail('JSON có trường lặp: ' + key[:80])
        result[key] = value
    return result


def safe_path(name):
    path = PurePosixPath(name)
    return (
        bool(name)
        and not path.is_absolute()
        and '..' not in path.parts
        and '\\' not in name
        and str(path) == name
    )


def parse_file(raw: bytes, content_type: str):
    """Return document with asset placeholders plus normalized images, no writes."""
    files = {}
    if content_type == 'application/zip':
        if len(raw) > MAX_ZIP:
            fail('ZIP tối đa 34 MiB', 413)
        try:
            # Reject oversized central directories before ZipFile allocates an
            # object for each entry. ZIP64/multidisk are unnecessary under 34 MiB.
            end = raw.rfind(b'PK\x05\x06', max(0, len(raw) - 65557))
            if end < 0 or len(raw) - end < 22:
                fail('ZIP thiếu phần kết thúc hợp lệ')
            (
                disk,
                start_disk,
                disk_count,
                total_count,
                central_size,
                central_offset,
                comment_size,
            ) = struct.unpack_from('<4H2IH', raw, end + 4)
            if (
                disk
                or start_disk
                or disk_count != total_count
                or total_count > 101
                or central_size > 128 * 1024
                or central_offset + central_size > end
                or end + 22 + comment_size != len(raw)
            ):
                fail('ZIP có quá nhiều mục hoặc directory không hợp lệ')
            with zipfile.ZipFile(BytesIO(raw)) as archive:
                entries = archive.infolist()
                names = [i.filename for i in entries]
                if len(entries) > 101 or len(set(names)) != len(names) or 'roles.json' not in names:
                    fail('ZIP cần một roles.json và tối đa 100 ảnh, không có đường dẫn trùng')
                total = 0
                for item in entries:
                    mode = item.external_attr >> 16
                    if (
                        not safe_path(item.filename)
                        or item.orig_filename != item.filename
                        or item.is_dir()
                        or item.flag_bits & 1
                        or stat.S_ISLNK(mode)
                        or (stat.S_IFMT(mode) not in (0, stat.S_IFREG))
                    ):
                        fail('ZIP có đường dẫn, liên kết hoặc mục không được phép')
                    limit = MAX_JSON if item.filename == 'roles.json' else MAX_UPLOAD_BYTES
                    if item.file_size > limit:
                        fail('Một mục trong ZIP vượt giới hạn kích thước', 413)
                    # Read at most limit+1, never trust central-directory totals alone.
                    with archive.open(item) as stream:
                        value = stream.read(limit + 1)
                    total += len(value)
                    if len(value) > limit or total > MAX_EXPANDED:
                        fail('ZIP sau giải nén vượt giới hạn 33 MiB', 413)
                    files[item.filename] = value
                manifest = files.pop('roles.json')
        except (
            zipfile.BadZipFile,
            RuntimeError,
            OSError,
            NotImplementedError,
            zlib.error,
            EOFError,
            ValueError,
        ):
            fail('Không đọc được ZIP hợp lệ')
    elif content_type == 'application/json':
        if len(raw) > MAX_JSON:
            fail('JSON tối đa 1 MiB', 413)
        manifest = raw
    else:
        fail('Chọn tệp JSON hoặc ZIP', 415)
    try:
        data = json.loads(
            manifest.decode('utf-8-sig'),
            object_pairs_hook=unique_json,
            parse_constant=lambda _: fail('JSON có giá trị số không hợp lệ'),
        )
        if not isinstance(data, dict) or type(data.get('schema_version')) is not int:
            fail('schema_version cần là số nguyên 1')
        doc = PortableDocument.model_validate(data)
        assets = {}
        paths = set()
        for asset in doc.assets:
            if (
                asset.key in assets
                or asset.path in paths
                or not safe_path(asset.path)
                or not asset.path.startswith('assets/')
            ):
                fail('Danh sách asset bị trùng hoặc có đường dẫn không hợp lệ')
            if asset.path not in files:
                fail('Thiếu ảnh: ' + asset.path)
            try:
                image, width, height = normalize_icon(files[asset.path], asset.content_type)
            except HTTPException as error:
                raise HTTPException(
                    error.status_code, f'Ảnh {asset.path}: {error.detail}'
                ) from None
            if len(image) > MAX_UPLOAD_BYTES:
                fail('Ảnh sau xử lý vượt 1 MiB', 413)
            assets[asset.key] = (image, width, height)
            paths.add(asset.path)
        if paths != set(files):
            fail('ZIP chứa tệp không được khai báo trong assets')
        if sum(len(i[0]) for i in assets.values()) > 32 * MIB:
            fail('Ảnh của một bộ tối đa 32 MiB', 413)
        roles, referenced = [], set()
        required = {'role_kind', 'request_phases', 'request_when_dead', 'host_contact', 'icon'}
        contact_fields = {'can_initiate', 'initiate_phases', 'reply_allowed', 'when_dead'}
        for index, value in enumerate(doc.roles):
            try:
                if not required <= value.keys() or 'icon_id' in value or 'icon_key' in value:
                    raise ValueError(
                        'Cần khai báo rõ quyền và icon portable; không được chứa ID nội bộ'
                    )
                if (
                    not isinstance(value.get('host_contact'), dict)
                    or set(value['host_contact']) != contact_fields
                ):
                    raise ValueError('host_contact cần đủ bốn quyền, không thêm trường khác')
                role = PortableRole.model_validate(value, strict=True)
                payload = role.model_dump(mode='json', exclude={'icon'})
                if role.icon.kind == 'asset':
                    if role.icon.key not in assets:
                        raise ValueError('Icon tham chiếu asset không tồn tại')
                    referenced.add(role.icon.key)
                    payload.update(icon_key='upload', icon_id=None, asset_key=role.icon.key)
                else:
                    payload.update(icon_key=role.icon.key, icon_id=None)
                roles.append(payload)
            except (ValidationError, ValueError, TypeError, AttributeError) as error:
                fail(f'Role #{index + 1}: {str(error)[:1000]}')
        if referenced != set(assets):
            fail('Có asset không được role nào sử dụng')
        document = {
            'name': doc.name,
            'description': doc.description,
            'roles': roles,
            'distribution_preferences': doc.distribution_preferences.model_dump(),
        }
        # Validate permissions/name/key uniqueness before accepting a stage.
        validation = {
            **document,
            'roles': [{k: v for k, v in r.items() if k != 'asset_key'} for r in roles],
        }
        # Temporary asset UUIDs permit strict RoleInput icon invariant validation only.
        from uuid import UUID

        for role in validation['roles']:
            if role['icon_key'] == 'upload':
                role['icon_id'] = UUID(int=1)
        LibraryDocument.model_validate(validation)
        return document, assets
    except (ValidationError, ValueError, UnicodeError, TypeError, RecursionError) as error:
        fail('Tệp role không hợp lệ: ' + str(error)[:1500])


def portable_parts(document, images, *, zip_format, allow_fallback=False, include_images=True):
    roles, assets, files = [], [], {}
    used = set()
    for raw in document['roles']:
        role = dict(raw)
        icon_id, icon_key = role.pop('icon_id', None), role.pop('icon_key')
        if icon_id and icon_key == 'upload':
            if not zip_format:
                if not allow_fallback:
                    fail(
                        'JSON không chứa ảnh tải lên. Chọn ZIP hoặc xác nhận dùng icon thay thế.',
                        409,
                    )
                role['icon'] = {'kind': 'builtin', 'key': 'generic'}
            else:
                key = 'icon-' + images[icon_id].checksum
                role['icon'] = {'kind': 'asset', 'key': key}
                if key not in used:
                    path = f'assets/{key}.png'
                    assets.append({'key': key, 'path': path, 'content_type': 'image/png'})
                    if include_images:
                        files[path] = images[icon_id].image_bytes
                    used.add(key)
        else:
            role['icon'] = {'kind': 'builtin', 'key': icon_key}
        roles.append(role)
    value = {
        'format': 'werewolf.roles',
        'schema_version': 1,
        'name': document['name'],
        'description': document['description'],
        'roles': roles,
        'distribution_preferences': document['distribution_preferences'],
        'assets': assets,
    }
    manifest = json.dumps(value, ensure_ascii=False, indent=2).encode()
    if len(manifest) > MAX_JSON:
        fail('Nội dung JSON vượt 1 MiB', 413)
    return manifest, files


def export_file(document, images, *, zip_format, allow_fallback=False):
    manifest, files = portable_parts(
        document, images, zip_format=zip_format, allow_fallback=allow_fallback
    )
    if not zip_format:
        return manifest
    output = BytesIO()
    with zipfile.ZipFile(output, 'w', compression=zipfile.ZIP_DEFLATED) as archive:
        archive.writestr('roles.json', manifest)
        for path, raw in files.items():
            archive.writestr(path, raw)
    return output.getvalue()
