"""도메인 사이 import 규칙 (규약 §2, ADR 0008).

import-linter 는 "같은 도메인 / 다른 도메인"을 구분하는 표현이 없어,
도메인 사이 규칙은 여기서 검사한다.
도메인은 router 나 service 모듈을 가진 `app` 의 하위 패키지로 자동으로 찾는다.

다른 도메인을 import 할 수 있는 경우는 아래뿐이다.
- dependencies → 다른 도메인의 dependencies, service : 다른 도메인의 service 를 주입받는다
- service → 다른 도메인의 service, schemas : 주입받은 service 의 타입,
  그 service 가 돌려준 값의 타입
- router → auth_sessions 의 dependencies, schemas : 로그인 사용자 확인(get_current_account)과
  그 타입(CurrentAccount). 모든 API 가 쓰는 인증 진입점이라 예외로 둔다 (규약 §15, ADR 0021)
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
# 인증 진입점: 어느 도메인의 router 든 이 도메인의 dependencies·schemas 를 쓸 수 있다.
_AUTH_DOMAIN = f"{_ROOT}.auth_sessions"
_ALLOWED_AUTH_LAYERS = frozenset({("router", "dependencies"), ("router", "schemas")})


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
                if pair in _ALLOWED_CROSS_DOMAIN:
                    continue
                if imported_domain == _AUTH_DOMAIN and pair in _ALLOWED_AUTH_LAYERS:
                    continue
                violations.append(f"{importer} → {imported}")

    assert violations == [], (
        "다른 도메인은 dependencies·service 를 통해서만 쓴다 (규약 §2):\n" + "\n".join(violations)
    )
