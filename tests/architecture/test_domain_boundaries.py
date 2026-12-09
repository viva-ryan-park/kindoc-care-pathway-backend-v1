"""도메인 사이 import 규칙 (규약 §2, ADR 0008).

import-linter 는 "같은 도메인 / 다른 도메인"을 구분하는 표현이 없어,
도메인 사이 규칙은 여기서 검사한다.
도메인은 router 나 service 모듈을 가진 `app` 의 하위 패키지로 자동으로 찾는다.

다른 도메인을 import 할 수 있는 경우는 아래뿐이다.
- dependencies → 다른 도메인의 dependencies, service : 다른 도메인의 service 를 주입받는다
- service → 다른 도메인의 service, schemas : 주입받은 service 의 타입,
  그 service 가 돌려준 값의 타입
그 밖의 경우 — 다른 도메인의 repository, router 에서 다른 도메인 — 는 모두 위반이다.
"""

from functools import cache

import grimp

_ROOT = "app"
_DOMAIN_MARKERS = ("router", "service")
_ALLOWED_CROSS_DOMAIN = frozenset(
    {
        ("dependencies", "dependencies"),
        ("dependencies", "service"),
        ("service", "service"),
        ("service", "schemas"),
    }
)


@cache
def _graph() -> grimp.ImportGraph:
    return grimp.build_graph(_ROOT)


def _domains() -> set[str]:
    graph = _graph()
    return {
        package
        for package in graph.find_children(_ROOT)
        if any(f"{package}.{marker}" in graph.modules for marker in _DOMAIN_MARKERS)
    }


def _domain_of(module: str, domains: set[str]) -> str | None:
    for domain in domains:
        if module == domain or module.startswith(f"{domain}."):
            return domain
    return None


def _layer_of(module: str, domain: str) -> str:
    """app.products.service → service"""
    return module.removeprefix(f"{domain}.").split(".")[0]


def test_domains_are_found() -> None:
    assert f"{_ROOT}.health" in _domains()


def test_cross_domain_imports_go_through_service() -> None:
    graph = _graph()
    domains = _domains()
    violations = []
    for domain in sorted(domains):
        for importer in sorted(graph.find_descendants(domain)):
            for imported in sorted(graph.find_modules_directly_imported_by(importer)):
                imported_domain = _domain_of(imported, domains)
                if imported_domain is None or imported_domain == domain:
                    continue
                pair = (_layer_of(importer, domain), _layer_of(imported, imported_domain))
                if pair not in _ALLOWED_CROSS_DOMAIN:
                    violations.append(f"{importer} → {imported}")

    assert violations == [], (
        "다른 도메인은 dependencies·service 를 통해서만 쓴다 (규약 §2):\n" + "\n".join(violations)
    )
