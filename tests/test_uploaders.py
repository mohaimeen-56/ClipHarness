import pytest

from clipharness.config import PublishConfig, YouTubeConfig
from clipharness.scheduling import privacy_for
from clipharness.uploaders import UploadError
from clipharness.uploaders.youtube import build_body

META = {"title": "T", "description": "D", "tags": ["a", "b"]}


def test_privacy_requires_public_approval():
    assert privacy_for(PublishConfig(made_for_kids=False)) == "private"
    assert privacy_for(PublishConfig(made_for_kids=False,
                                     youtube=YouTubeConfig(privacy_if_not_approved="unlisted"))) == "unlisted"
    assert privacy_for(PublishConfig(made_for_kids=False, public_approved=True)) == "public"


def test_build_body():
    body = build_body(META, "private", False, "20", "en")
    assert body["snippet"]["categoryId"] == "20"
    assert body["snippet"]["tags"] == ["a", "b"]
    assert body["status"] == {"privacyStatus": "private", "selfDeclaredMadeForKids": False, "embeddable": True}


def test_build_body_rejects_bad_privacy():
    with pytest.raises(UploadError):
        build_body(META, "everyone", False, "20", "en")
