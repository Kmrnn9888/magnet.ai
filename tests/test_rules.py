"""judge() decides "can this even run here" — the one place a model is not allowed.

These tests pin the semantics, not the wording:
  * anything jailed is "no", and stays "no" no matter how good the seeds are
  * the reason survives: reasons accumulate, nothing soft overwrites them
  * seeds/size only ever soften to "warn"
  * release-group names are tagged as a fact, never as a quality mark
"""
from magnet_ai.rules import (GOOD, JAIL, MIN_SIZE, RELEASE_GROUP, STUB, annotate,
                             category, judge, size_floor)


def test_clean_release_is_ok():
    r = judge({"name": "Some.Movie.1080p.BluRay.x264", "seeds": 500, "size": 4 * 1024 ** 3})
    assert r["verdict"] == "ok"
    assert r["note"] == ""
    assert ("1080p", "") in r["tags"]


def test_kernel_anticheat_is_no():
    for name in ("Game-EAC-CODEX", "Game [BattlEye]", "Valorant", "Game-DENUVO"):
        assert judge({"name": name, "seeds": 999})["verdict"] == "no", name


def test_linux_and_patch_only_are_no():
    assert judge({"name": "Thing [Linux] x86_64", "seeds": 99})["verdict"] == "no"
    assert judge({"name": "Game-Update only", "seeds": 99})["verdict"] == "no"


def test_jailed_reason_is_not_replaced_by_soft_checks():
    """The regression: a jailed release with 0 seeds used to report 「种子太少」."""
    r = judge({"name": "Game-DENUVO", "seeds": 0, "size": 1024})
    assert r["verdict"] == "no"
    assert "Wine 基本过不去" in r["note"]
    assert "种子太少" not in r["note"]


def test_reasons_accumulate_when_several_rules_hit():
    r = judge({"name": "Game EAC + BattlEye", "seeds": 500})
    assert r["verdict"] == "no"
    assert "内核驱动" in r["note"] and "线上无解" in r["note"]


def test_few_seeds_warn():
    assert judge({"name": "Movie.1080p", "seeds": 1})["verdict"] == "warn"


def test_tiny_size_warns_and_keeps_both_reasons():
    r = judge({"name": "Movie.1080p", "seeds": 1, "size": 1024})
    assert r["verdict"] == "warn"
    assert "种子太少" in r["note"] and "假种" in r["note"]


def test_unknown_size_does_not_warn_by_itself():
    assert judge({"name": "Movie.1080p", "seeds": 50, "size": 0})["verdict"] == "ok"


def test_release_groups_are_not_in_the_quality_list():
    good_labels = {label for _, label, _ in GOOD}
    assert not good_labels & {"CPY", "CODEX", "PLAZA", "RUNE", "Razor1911"}
    r = judge({"name": "Game-CODEX", "seeds": 500})
    assert ("CODEX", "") in r["tags"]
    assert r["verdict"] == "ok"          # tagged, not praised and not jailed


def test_tables_keep_their_shape():
    for table in (JAIL, GOOD, RELEASE_GROUP):
        for row in table:
            assert len(row) == 3


def test_annotate_mutates_in_place_and_returns_rows():
    rows = [{"name": "A-DENUVO", "seeds": 5}, {"name": "B.1080p", "seeds": 50}]
    out = annotate(rows)
    assert out is rows
    assert [r["verdict"] for r in rows] == ["no", "ok"]


# ---- size floor is per category: a 2MB epub is fine, a 2MB "movie" is not ----

def test_category_guesses_the_kind():
    assert category("Some.Movie.1080p.BluRay") == "video"
    assert category("Some.Book.epub") == "ebook"
    assert category("Album.FLAC") == "audio"
    assert category("Game-CODEX") == "game"
    assert category("SomeApp.dmg") == "software"
    assert category("mystery-thing") == "other"


def test_size_floor_tracks_category():
    assert size_floor("Movie.1080p") == MIN_SIZE["video"]
    assert size_floor("Book.epub") == MIN_SIZE["ebook"]
    assert size_floor("mystery-thing") == STUB


def test_small_but_real_ebook_is_not_a_fake():
    """The regression: a 2MB epub used to be flagged 「体积异常小」 by the 200MB floor."""
    r = judge({"name": "Some.Novel.epub", "seeds": 50, "size": 2 * 1024 ** 2})
    assert r["verdict"] == "ok"
    assert "假种" not in r["note"]


def test_small_but_real_audio_is_not_a_fake():
    r = judge({"name": "Track.FLAC", "seeds": 50, "size": 30 * 1024 ** 2})
    assert r["verdict"] == "ok"
    assert "假种" not in r["note"]


def test_a_stub_movie_still_warns():
    r = judge({"name": "Movie.1080p", "seeds": 50, "size": 5 * 1024 ** 2})
    assert r["verdict"] == "warn"
    assert "假种" in r["note"]


def test_a_stub_game_still_warns():
    r = judge({"name": "Game-CODEX", "seeds": 50, "size": 20 * 1024 ** 2})
    assert r["verdict"] == "warn"
    assert "假种" in r["note"]


def test_unknown_kind_uses_the_global_floor():
    assert judge({"name": "mystery-thing", "seeds": 50, "size": STUB - 1})["verdict"] == "warn"
    assert judge({"name": "mystery-thing", "seeds": 50, "size": STUB})["verdict"] == "ok"
