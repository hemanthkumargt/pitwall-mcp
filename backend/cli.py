"""`pitwall` CLI.  python -m backend.cli analyze "Compare Verstappen vs Norris braking points Turn 1 Lap 18" """
from __future__ import annotations

import json
from typing import Optional

import typer
from rich import print as rprint  # typer depends on rich

from .agents import PitWallTeam

app = typer.Typer(help="PitWall-MCP: F1 telemetry engineering agent", no_args_is_help=True)


@app.command()
def analyze(question: str, json_out: bool = typer.Option(False, "--json", help="Print the full JSON diagnostic"),
            show_code: bool = typer.Option(True, help="Print the generated script")) -> None:
    """Run the Strategist -> Coder -> Judge team on a question."""
    def emit(e: dict) -> None:
        if e.get("type") == "step" and not json_out:
            rprint(f"[bold cyan]{e['agent']}[/] {e['message']}")

    out = PitWallTeam().analyze(question, emit)
    if json_out:
        typer.echo(json.dumps(out, indent=2, default=str))
        return
    if show_code:
        rprint("\n[dim]--- generated script ---[/]")
        typer.echo(out["code"])
    rprint(f"\n[bold]status:[/] {out['status']}   [bold]verified:[/] {out['verdict']['verified'] if out['verdict'] else 'n/a'}   {out['total_ms']} ms")
    if out["execution"]["result"] is not None:
        typer.echo(json.dumps(out["execution"]["result"], indent=2))
    if out["ast"]["violations"]:
        rprint("[red]blocked:[/] " + "; ".join(out["ast"]["violations"]))


@app.command("generate-fixtures")
def generate_fixtures(hz: int = 50) -> None:
    """(Re)generate the synthetic race fixtures."""
    import importlib.util, pathlib
    spec = importlib.util.spec_from_file_location("gen", pathlib.Path(__file__).resolve().parent.parent / "data" / "generate_fixtures.py")
    mod = importlib.util.module_from_spec(spec)  # type: ignore[arg-type]
    spec.loader.exec_module(mod)  # type: ignore[union-attr]
    typer.echo(json.dumps(mod.generate(hz=hz), indent=2))


@app.command()
def serve(port: int = 8000, host: Optional[str] = "0.0.0.0") -> None:
    """Start the FastAPI server."""
    import uvicorn
    uvicorn.run("backend.api:app", host=host or "0.0.0.0", port=port)


if __name__ == "__main__":
    app()
