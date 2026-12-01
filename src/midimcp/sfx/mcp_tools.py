"""MCP tools for the sound effects area (registered by :mod:`midimcp.mcp_server`)."""

from __future__ import annotations

import json
from collections.abc import Callable
from typing import TYPE_CHECKING, Annotated, Any, Literal

from pydantic import Field

from midimcp.mcp_schema import portable_schema
from midimcp.sfx.model import Effects, Layer, SfxPatch
from midimcp.sfx.service import MAX_VARIATIONS
from midimcp.sfx.templates import CATEGORIES, TEMPLATES, get_sfx_template, list_sfx_templates

if TYPE_CHECKING:
    from mcp.server.mcpserver import MCPServer

    from midimcp.context import AppContext

SFX_INSTRUCTIONS = """\
Sound effects (game SFX) are separate from songs. Workflow: list_sfx_templates (pick
style retro or realistic) -> create_sfx with template_id and plain controls (size, heat,
material...) -> render_sfx and read its analysis (duration, peak, band energy, attack)
-> update_sfx(controls=...) or update_sfx_layer for finer changes -> export_sfx or
make_sfx_variations for several slightly different takes. Changes need
expected_revision, like songs."""

Style = Literal["retro", "realistic"]


def sfx_schema_hints() -> dict[str, dict[str, dict[str, Any]]]:
    """Explicit properties for the free-form object parameters, for portable schemas."""
    controls: dict[str, dict[str, Any]] = {}
    for template in TEMPLATES.values():
        for control in template.controls:
            controls.setdefault(
                control.name,
                {"type": "number", "description": f"{control.description} (template control)"},
            )
    layer = portable_schema(Layer.model_json_schema(by_alias=True))["properties"]
    effects = portable_schema(Effects.model_json_schema(by_alias=True))["properties"]
    return {
        "create_sfx": {"controls": controls, "layers[]": layer, "effects": effects},
        "update_sfx": {"controls": controls, "layers[]": layer, "effects": effects},
        "update_sfx_layer": {"changes": layer},
    }


def register_sfx_tools(
    server: MCPServer, ctx: AppContext, tool_errors: Callable[[Any], Any]
) -> None:
    sfx = ctx.sfx

    @server.resource(
        "midimcp://schema/sfx", name="Sound effect JSON Schema", mime_type="application/json"
    )
    def sfx_schema() -> str:
        return json.dumps(SfxPatch.model_json_schema(by_alias=True))

    @server.tool(name="list_sfx_templates")
    @tool_errors
    def list_sfx_templates_tool(
        style: Style | None = None,
        category: Annotated[
            str | None, Field(description=f"One of: {', '.join(CATEGORIES)}")
        ] = None,
    ) -> dict[str, Any]:
        """Sound effect templates. style retro = 8-bit/16-bit chip sounds; realistic =
        natural game sounds. Each lists controls with ranges and defaults."""
        return {
            "templates": list_sfx_templates(style, category),
            "categories": list(CATEGORIES),
            "styles": ["retro", "realistic"],
        }

    @server.tool(name="get_sfx_template")
    @tool_errors
    def get_sfx_template_tool(template_id: str) -> dict[str, Any]:
        """One template's controls plus the layers and effects its default controls make."""
        template = get_sfx_template(template_id)
        recipe = template.build(template.resolve_controls({}))
        return {
            **template.summary_dict(),
            "defaultLayers": [layer.to_json_dict() for layer in recipe.layers],
            "defaultEffects": recipe.effects.to_json_dict(),
        }

    @server.tool()
    @tool_errors
    def create_sfx(
        title: str,
        template_id: Annotated[
            str | None, Field(description="e.g. realistic-fireball; omit for a custom sound")
        ] = None,
        controls: Annotated[
            dict[str, float] | None,
            Field(description="Template controls, e.g. {size: 0.8, heat: 0.7}; others default"),
        ] = None,
        style: Annotated[Style | None, Field(description="Custom sounds only")] = None,
        category: str | None = None,
        layers: Annotated[
            list[dict[str, Any]] | None,
            Field(description="Custom sounds only: layers per midimcp://schema/sfx"),
        ] = None,
        effects: Annotated[dict[str, Any] | None, Field(description="Custom sounds only")] = None,
        seed: Annotated[int, Field(ge=0, le=2**31 - 1)] = 1,
        gain_db: Annotated[float, Field(ge=-60, le=12)] = 0.0,
        tags: list[str] | None = None,
    ) -> dict[str, Any]:
        """Create a sound effect at revision 1, from a template or from your own layers."""
        snap = sfx.create(
            title,
            template_id=template_id,
            controls=controls,
            style=style,
            category=category,
            layers=layers,
            effects=effects,
            seed=seed,
            gain_db=gain_db,
            tags=tags,
            author="agent",
        )
        return sfx.view(snap)

    @server.tool()
    @tool_errors
    def list_sfx(
        style: Style | None = None,
        search: Annotated[str | None, Field(description="Words matched in title/tags")] = None,
    ) -> dict[str, Any]:
        """Saved sound effects, newest revision of each."""
        return {"sfx": sfx.list(style, search)}

    @server.tool()
    @tool_errors
    def get_sfx(sfx_id: str, revision: int | None = None) -> dict[str, Any]:
        """A sound effect's full patch (layers, effects, controls) and revision."""
        return sfx.view(sfx.get(sfx_id, revision))

    @server.tool()
    @tool_errors
    def list_sfx_revisions(sfx_id: str) -> dict[str, Any]:
        """Revision history of a sound effect, newest first."""
        return {"sfxId": sfx_id, "revisions": sfx.store.list_revisions(sfx_id)}

    @server.tool()
    @tool_errors
    def update_sfx(
        sfx_id: str,
        expected_revision: int,
        controls: Annotated[
            dict[str, float] | None,
            Field(
                description="Template controls to change; rebuilds layers and effects from "
                "the template (replacing hand edits)"
            ),
        ] = None,
        title: str | None = None,
        seed: Annotated[int | None, Field(ge=0, le=2**31 - 1)] = None,
        gain_db: Annotated[float | None, Field(ge=-60, le=12)] = None,
        tail: Annotated[
            float | None, Field(ge=0, le=4, description="Seconds after the layers")
        ] = None,
        layers: Annotated[
            list[dict[str, Any]] | None, Field(description="Replace every layer")
        ] = None,
        effects: Annotated[
            dict[str, Any] | None,
            Field(description="Merged into the effect chain, e.g. {reverb: {mix: 0.4}}"),
        ] = None,
        tags: list[str] | None = None,
    ) -> dict[str, Any]:
        """Change a sound effect as a new revision."""
        snap = sfx.update(
            sfx_id,
            expected_revision,
            title=title,
            controls=controls,
            seed=seed,
            gain_db=gain_db,
            tail=tail,
            layers=layers,
            effects=effects,
            tags=tags,
            author="agent",
        )
        return sfx.view(snap)

    @server.tool()
    @tool_errors
    def update_sfx_layer(
        sfx_id: str,
        expected_revision: int,
        layer_id: str,
        changes: Annotated[
            dict[str, Any] | None,
            Field(
                description="Fields merged into the layer, e.g. {frequency: 900, envelope: "
                "{decay: 0.4}}; for a new layer id include a source"
            ),
        ] = None,
        remove: bool = False,
    ) -> dict[str, Any]:
        """Change, add or remove one layer as a new revision."""
        snap = sfx.update_layer(
            sfx_id, expected_revision, layer_id, changes=changes, remove=remove, author="agent"
        )
        return sfx.view(snap)

    @server.tool()
    @tool_errors
    def render_sfx(sfx_id: str, revision: int | None = None) -> dict[str, Any]:
        """Render to a 48 kHz stereo WAV and return numbers to judge it by: duration,
        audible length, peak and RMS dBFS, attack time, spectral centroid, and the share
        of energy in octave bands from 31.5 Hz to 16 kHz."""
        return sfx.render(sfx_id, revision)

    @server.tool()
    @tool_errors
    def export_sfx(
        sfx_id: str,
        format: Literal["wav", "mp3"] = "wav",
        revision: int | None = None,
        bitrate: Literal[128, 192, 256, 320] = 192,
    ) -> dict[str, Any]:
        """Write the sound into its exports folder for download (downloadPath)."""
        return sfx.export(sfx_id, format, revision=revision, bitrate=bitrate)

    @server.tool()
    @tool_errors
    def make_sfx_variations(
        sfx_id: str,
        count: Annotated[int, Field(ge=1, le=MAX_VARIATIONS)] = 5,
        amount: Annotated[
            float,
            Field(ge=0, le=1, description="0 = identical but new noise, 1 = clearly different"),
        ] = 0.5,
        seed: Annotated[int, Field(ge=0, le=2**31 - 1)] = 1,
        revision: int | None = None,
        format: Literal["wav", "mp3"] = "wav",
    ) -> dict[str, Any]:
        """Export several seeded takes with small pitch, level, timing and tone differences,
        so a sound repeated in a game does not sound mechanical. The saved sound is unchanged."""
        return sfx.variations(
            sfx_id, count, amount=amount, seed=seed, revision=revision, fmt=format
        )
