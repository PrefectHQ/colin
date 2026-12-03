"""LLM blocks select the same namespaces used by direct provider calls."""

from unittest.mock import AsyncMock, MagicMock

import pytest
from jinja2 import TemplateRuntimeError

from colin.compiler.renderer import TemplateRenderer
from colin.models import Manifest
from colin.providers.llm import LLMProvider
from colin.providers.manager import ProviderManager


@pytest.fixture
def routes(monkeypatch: pytest.MonkeyPatch) -> tuple[TemplateRenderer, AsyncMock, AsyncMock]:
    manager = ProviderManager()
    default = LLMProvider(model="test")
    fast = LLMProvider(model="test")
    default_call = AsyncMock(return_value="default response")
    fast_call = AsyncMock(return_value="fast response")
    monkeypatch.setattr(default, "_complete", default_call)
    monkeypatch.setattr(fast, "_complete", fast_call)
    manager.register(default, config_hash="default-config")
    manager.register(fast, instance="fast", config_hash="fast-config")
    return TemplateRenderer(manager), default_call, fast_call


async def test_named_provider_block(routes: tuple[TemplateRenderer, AsyncMock, AsyncMock]) -> None:
    renderer, default, fast = routes
    result = await renderer.render("{% llm provider=colin.llm.fast %}hello{% endllm %}")
    assert result.content == "fast response"
    default.assert_not_awaited()
    fast.assert_awaited_once_with(
        "hello", model=None, instructions=None, _position_id="llm_1_1", _cache=True
    )
    configs = [ref for ref in result.refs if ref.method == "config"]
    assert [(ref.provider, ref.connection) for ref in configs] == [("llm", "fast")]
    assert result.ref_versions[configs[0].key()] == "fast-config"


@pytest.mark.parametrize("argument", ["", "provider=none"])
async def test_default_provider_unchanged(
    routes: tuple[TemplateRenderer, AsyncMock, AsyncMock], argument: str
) -> None:
    renderer, default, fast = routes
    result = await renderer.render("{% llm " + argument + " %}hello{% endllm %}")
    assert result.content == "default response"
    default.assert_awaited_once()
    fast.assert_not_awaited()


async def test_named_provider_with_overrides(
    routes: tuple[TemplateRenderer, AsyncMock, AsyncMock],
) -> None:
    renderer, default, fast = routes
    await renderer.render(
        '{% llm provider=colin.llm.fast model="override" instructions="brief" '
        '_cache_id="summary" _cache=false %}{{ "rendered" }} body{% endllm %}'
    )
    default.assert_not_awaited()
    fast.assert_awaited_once_with(
        "rendered body",
        model="override",
        instructions="brief",
        _position_id="summary",
        _cache=False,
    )


async def test_provider_can_be_selected_by_expression(
    routes: tuple[TemplateRenderer, AsyncMock, AsyncMock],
) -> None:
    renderer, default, fast = routes
    result = await renderer.render(
        '{% set route = "fast" %}{% llm provider=colin.llm[route] %}hello{% endllm %}'
    )
    assert result.content == "fast response"
    default.assert_not_awaited()
    fast.assert_awaited_once()


async def test_named_provider_without_default(monkeypatch: pytest.MonkeyPatch) -> None:
    manager = ProviderManager()
    provider = LLMProvider(model="test")
    complete = AsyncMock(return_value="named only")
    monkeypatch.setattr(provider, "_complete", complete)
    manager.register(provider, instance="fast")
    result = await TemplateRenderer(manager).render(
        "{% llm provider=colin.llm.fast %}hello{% endllm %}"
    )
    assert result.content == "named only"
    complete.assert_awaited_once()


@pytest.mark.parametrize("argument", ['"fast"', "colin.llm.missing", "42"])
async def test_invalid_provider_does_not_fall_back(
    routes: tuple[TemplateRenderer, AsyncMock, AsyncMock], argument: str
) -> None:
    renderer, default, fast = routes
    with pytest.raises(TemplateRuntimeError, match="provider must be an LLM namespace"):
        await renderer.render("{% llm provider=" + argument + " %}hello{% endllm %}")
    default.assert_not_awaited()
    fast.assert_not_awaited()


async def test_provider_cache_isolation_and_reuse(mock_agent: MagicMock) -> None:
    manager = ProviderManager()
    manager.register(LLMProvider(model="test", instructions="default"))
    manager.register(LLMProvider(model="test", instructions="fast"), instance="fast")
    renderer = TemplateRenderer(manager)
    manifest = Manifest()
    template = (
        "{% llm %}same prompt{% endllm %}{% llm provider=colin.llm.fast %}same prompt{% endllm %}"
    )
    first = await renderer.render(template, manifest=manifest)
    assert len(first.llm_calls) == 2
    assert mock_agent.return_value.run.await_count == 2
    await renderer.render(template, manifest=manifest)
    assert mock_agent.return_value.run.await_count == 2
