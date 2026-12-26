from __future__ import annotations

from studio_backend import karen as karen_planner


def _plan(message: str) -> dict:
    return karen_planner.parse_intent(message, projects=[], agents=[], rooms=[], providers=[])


def test_project_name_strips_filler_words() -> None:
    message = (
        "یه پروژه بساز تو درایو D این پروژه یه سایت برای خود این برنامه neuroforge studio beta هست و با تمام ایجنت ها "
        "مثل یه تیم حرفه ای برنامه نویسی یه سایت کامل تو زمینه معرفی و دانلود این محصول بهم بده اسم پروژه هم NeuroForge-Studio"
    )
    assert karen_planner._extract_project_name(message) == "NeuroForge-Studio"
    plan = _plan(message)
    assert plan["intent"] == "project.create"
    assert plan["actions"][0]["args"]["name"] == "NeuroForge-Studio"
    assert plan["actions"][0]["args"]["drive_root"] == "D:\\"


def test_drive_typo_is_a_drive_not_a_file() -> None:
    message = "یه پروژه بساز تو فایل D این پروژه یه سایت برای خود این برنامه هست اسم پروژه هم landing"
    plan = _plan(message)
    assert plan["intent"] == "project.create", plan
    args = plan["actions"][0]["args"]
    assert args["name"] == "landing"
    assert args["drive_root"] == "D:\\"


def test_clarify_answer_with_a_location_is_not_a_name() -> None:
    message = "یه پروژه بساز — مسیر: D:\\ — پاسخ من: توی فایل D یه پوشه با یه اسمی که می خوای درست کن که بخوره به پروژه"
    plan = _plan(message)
    assert plan["intent"] == "project.create", plan
    args = plan["actions"][0]["args"]
    assert args["name"] == ""
    assert args["drive_root"] == "D:\\"


def test_real_file_request_still_works() -> None:
    plan = _plan("فایل notes.txt رو بساز با متن سلام")
    assert plan["intent"] == "file.write", plan
    assert plan["actions"][0]["args"]["path"] == "notes.txt"


def test_sentence_fragments_are_not_project_names() -> None:
    for value in ("خود این برنامه هست", "توی فایل D یه پوشه", "پروژه هم", "درایو D", "یه سایت برای خود این برنامه"):
        assert karen_planner._valid_project_name(value) == "", value
