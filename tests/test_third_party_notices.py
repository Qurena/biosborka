"""THIRD_PARTY_NOTICES.md не должен расходиться с uv.lock."""

import re
import tomllib
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
NOTICES = (ROOT / "THIRD_PARTY_NOTICES.md").read_text(encoding="utf-8")
LOCK = tomllib.loads((ROOT / "uv.lock").read_text(encoding="utf-8"))
PROJECT = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))["project"]


def normalize(name: str) -> str:
    name = re.sub(r"\s*\(.*\)", "", name).replace("`", "").strip()
    return name.lower().replace("_", "-")


def table_rows() -> dict[str, list[str]]:
    rows: dict[str, list[str]] = {}
    for line in NOTICES.splitlines():
        if line.startswith("|") and not set(line) <= set("|- "):
            cells = [cell.strip() for cell in line.strip("|").split("|")]
            rows[normalize(cells[0])] = cells
    return rows


def locked_packages() -> dict[str, str]:
    return {
        package["name"]: package["version"]
        for package in LOCK["package"]
        if package["name"] != PROJECT["name"]
    }


def test_every_locked_package_is_listed_with_the_locked_version():
    rows = table_rows()
    missing = [name for name in locked_packages() if normalize(name) not in rows]
    assert not missing, f"Нет в THIRD_PARTY_NOTICES.md: {missing}"
    wrong = {
        name: (version, rows[normalize(name)][1])
        for name, version in locked_packages().items()
        if rows[normalize(name)][1] != version
    }
    assert not wrong, f"Версии расходятся с uv.lock (lock, документ): {wrong}"


def test_every_package_has_a_license():
    rows = table_rows()
    for name in locked_packages():
        license_cell = rows[normalize(name)][2]
        assert license_cell and "не указана" not in license_cell, name


def test_direct_dependencies_from_pyproject_are_listed():
    pyproject = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))
    declared = list(pyproject["project"]["dependencies"])
    for group in pyproject.get("dependency-groups", {}).values():
        declared += group
    assert len(declared) >= 10
    names = {normalize(re.split(r"[\[<>=!~ ]", spec, maxsplit=1)[0]) for spec in declared}
    assert names <= set(table_rows()), names - set(table_rows())


def test_no_secrets_or_keys_in_notices():
    assert not re.search(r"sk-[A-Za-z0-9]{10,}", NOTICES)
    assert "api_key" not in NOTICES.lower()


def test_document_lists_every_allowed_llm_and_pinned_model_revision():
    from app.ml.retriever import REPOSITORY, REVISION
    from app.ml.settings import MODELS

    for model in MODELS:
        assert f"`{model}`" in NOTICES, model
    assert REPOSITORY in NOTICES and REVISION in NOTICES


def test_document_states_where_the_key_lives_and_that_data_stay_out_of_git():
    assert (
        "Ключ API выдан организаторами, в репозитории, образах и браузерном коде его нет" in NOTICES
    )
    assert "в Git не" in NOTICES
    assert "mxbai-rerank-base-v2" in NOTICES
