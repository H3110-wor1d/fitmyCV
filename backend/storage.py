import anyio
from supabase import Client, create_client

from config import get_settings

_supabase_client: Client | None = None


def get_supabase_client() -> Client:
    global _supabase_client
    if _supabase_client is None:
        settings = get_settings()
        _supabase_client = create_client(settings.supabase_url, settings.supabase_service_role_key)
    return _supabase_client


async def upload_private_file(bucket: str, path: str, content: bytes, content_type: str | None = None) -> None:
    def _upload() -> None:
        options = {"upsert": "false"}
        if content_type:
            options["content-type"] = content_type
        get_supabase_client().storage.from_(bucket).upload(path=path, file=content, file_options=options)

    await anyio.to_thread.run_sync(_upload)


async def create_signed_url(bucket: str, path: str, expires_in: int | None = None, download_filename: str | None = None) -> str:
    ttl = expires_in or get_settings().generated_signed_url_ttl_seconds

    def _sign():
        options = {}
        if download_filename:
            options["download"] = download_filename
        return get_supabase_client().storage.from_(bucket).create_signed_url(path=path, expires_in=ttl, options=options)

    response = await anyio.to_thread.run_sync(_sign)
    url = ""
    if isinstance(response, dict):
        url = response.get("signedURL") or response.get("signedUrl") or response.get("signed_url") or ""
    else:
        url = getattr(response, "signed_url", None) or getattr(response, "signedURL", None) or ""

    if url and download_filename:
        from urllib.parse import quote
        encoded_filename = quote(download_filename)
        if "?" in url:
            url = f"{url}&download={encoded_filename}"
        else:
            url = f"{url}?download={encoded_filename}"

    return url
