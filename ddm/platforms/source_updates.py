"""Read-only release checks for source installations without native packages."""
from ..update_version import app_tag, update_key


def latest_release(client, current_version, current_revision=0):
    from .. import online
    current = update_key(current_version, current_revision)
    best, offer = current, None
    for release in online.releases(online.APP_REPOSITORY, client):
        if release.get('draft') or release.get('prerelease'):
            continue
        try:
            version, revision = app_tag(release.get('tag_name', ''))
            key = update_key(version, revision)
        except ValueError:
            continue
        if key <= best:
            continue
        tag = release['tag_name']
        best = key
        offer = dict(version=version, revision=revision, release_tag=tag,
                     source_only=True, notes=release.get('body') or '暂无更新说明',
                     published_at=release.get('published_at', ''),
                     release_url=f'https://github.com/{online.APP_REPOSITORY}/releases/tag/{tag}')
    return offer
