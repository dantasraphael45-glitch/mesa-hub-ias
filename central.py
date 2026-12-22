"""CLI da Mesa. O agente no Cursor usa estes comandos para falar com as outras IAs."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from mesa.config import load_dotenv  # noqa: E402
from mesa import ops, providers, reserva, store  # noqa: E402
from mesa.server import serve  # noqa: E402


def _print(payload: dict, as_json: bool) -> None:
    if as_json:
        print(json.dumps(payload, ensure_ascii=False, indent=2))
        return
    outputs = payload.get("outputs") or []
    print(f"#{payload.get('id')} {payload.get('op')} {'ok' if payload.get('ok') else 'parcial/erro'}")
    for item in outputs:
        header = item["provider"]
        if item.get("task_id"):
            header += f" · {item['task_id']}"
        if item.get("model"):
            header += f" · {item['model']}"
        if item.get("effort"):
            header += f" · {item['effort']}"
        if item.get("ms") is not None:
            header += f" · {item['ms']} ms"
        if item.get("cost_usd") is not None:
            header += f" · ${item['cost_usd']:.4f}"
        print(f"\n--- {header} ---")
        if item.get("ok"):
            print(item.get("text") or "")
        else:
            print(f"ERRO: {item.get('error')}")


def _dispatch(plan_path: str) -> dict:
    raw = Path(plan_path).read_text(encoding="utf-8")
    data = json.loads(raw)
    tasks = data.get("tasks") if isinstance(data, dict) else data
    if not isinstance(tasks, list):
        raise ValueError("O plano precisa ser uma lista de tarefas ou um objeto com a chave tasks.")
    return ops.dispatch(tasks)


def main(argv: list[str] | None = None) -> int:
    try:
        load_dotenv()  # .env estragado não pode impedir a Mesa de subir
    except Exception as exc:  # noqa: BLE001
        print(f"Aviso: não consegui ler o .env ({type(exc).__name__}).", file=sys.stderr)
    parser = argparse.ArgumentParser(prog="central", description="Mesa — operar Claude e Codex")
    common = argparse.ArgumentParser(add_help=False)
    common.add_argument("--json", action="store_true", help="Saída só em JSON")
    sub = parser.add_subparsers(dest="cmd", required=True)

    sub.add_parser("status", parents=[common], help="Quem está disponível")

    ask = sub.add_parser("ask", parents=[common], help="Perguntar a uma IA")
    ask.add_argument("provider", choices=["auto", "cursor", "claude", "codex", "gpt", "chatgpt", "openai", "anthropic"])
    ask.add_argument("prompt", nargs="+")
    ask.add_argument("--model", help="Ex.: sonnet, opus, haiku ou gpt-6-astra")
    ask.add_argument("--effort", help="low, medium, high, xhigh ou max")
    ask.add_argument("--system")

    council = sub.add_parser("council", parents=[common], help="O mesmo pedido para Claude e Codex")
    council.add_argument("prompt", nargs="+")
    council.add_argument("--system")
    council.add_argument("--claude-model")
    council.add_argument("--codex-model")
    council.add_argument("--claude-effort")
    council.add_argument("--codex-effort")

    chain = sub.add_parser("chain", parents=[common], help="Uma IA continua o trabalho da outra")
    chain.add_argument("steps", help="Ex.: claude:sonnet:high,codex:gpt-6-astra:medium")
    chain.add_argument("prompt", nargs="+")
    chain.add_argument("--system")

    talk = sub.add_parser("conversa", parents=[common], help="Claude e Codex conversam; o Cursor conduz")
    talk.add_argument("prompt", nargs="+")

    dispatch = sub.add_parser("dispatch", parents=[common], help="Dividir o trabalho em partes paralelas")
    dispatch.add_argument("plan", help="JSON com a lista de tarefas")

    history = sub.add_parser("history", parents=[common], help="Últimas operações")
    history.add_argument("--limit", type=int, default=10)
    history.add_argument("--q", help="Busca no texto do pedido")

    fila = sub.add_parser("fila", parents=[common], help="Pedidos que ficaram para o agente do Cursor")
    fila.add_argument("--limpar", action="store_true", help="Esvazia a fila depois de mostrar")

    serve_cmd = sub.add_parser("serve", help="Abrir a tela local")
    serve_cmd.add_argument("--port", type=int, default=8787)

    args = parser.parse_args(argv)
    try:
        reserva.ler_config()  # instalação nova ou antiga: decidido antes do primeiro pedido entrar no histórico
    except Exception:  # noqa: BLE001 - sem ler, o pedido usa a permissão segura
        pass
    try:
        if args.cmd == "status":
            payload = providers.status()
            if args.json:
                print(json.dumps(payload, ensure_ascii=False, indent=2))
            else:
                for item in payload["providers"]:
                    mark = "pronto" if item["available"] else "ausente"
                    print(f"{item['label']}: {mark} — {item['detail']}")
            return 0
        if args.cmd == "history":
            runs = store.list_runs(args.limit, q=args.q)
            if args.json:
                print(json.dumps({"runs": runs}, ensure_ascii=False, indent=2))
            else:
                if not runs:
                    print("Nenhuma operação ainda.")
                for run in runs:
                    state = "ok" if run["ok"] else "erro"
                    preview = run["prompt"].replace("\n", " ")[:80]
                    print(f"#{run['id']} {run['created_at']} {run['op']} {state} — {preview}")
            return 0
        if args.cmd == "fila":
            items = providers.fila()
            if args.json:
                print(json.dumps({"items": items}, ensure_ascii=False, indent=2))
            elif not items:
                print("Fila vazia.")
            else:
                for item in items:
                    print(f"[{item['n']}] {item['at'] or '-'} · {item['effort']}\n{item['prompt']}\n")
            if args.limpar:
                providers.limpar_fila()
                if not args.json:
                    print("Fila limpa.")
            return 0
        if args.cmd == "serve":
            serve(args.port)
            return 0
        if args.cmd == "dispatch":
            payload = _dispatch(args.plan)
            _print(payload, args.json)
            return 0 if payload.get("ok") else 1
        prompt = " ".join(args.prompt).strip()
        if not prompt:
            print("Escreva um pedido.", file=sys.stderr)
            return 2
        if args.cmd == "ask":
            payload = ops.ask_one(
                args.provider, prompt, system=args.system, model=args.model, effort=args.effort
            )
        elif args.cmd == "conversa":
            payload = ops.conversa(prompt)
        elif args.cmd == "council":
            payload = ops.council(
                prompt,
                system=args.system,
                claude_model=args.claude_model,
                codex_model=args.codex_model,
                claude_effort=args.claude_effort,
                codex_effort=args.codex_effort,
            )
        else:
            steps = [part.strip() for part in args.steps.split(",") if part.strip()]
            payload = ops.chain(steps, prompt, system=args.system)
    except (ValueError, OSError, json.JSONDecodeError) as exc:
        print(str(exc), file=sys.stderr)
        return 2
    except KeyboardInterrupt:
        print("Interrompido.", file=sys.stderr)
        return 130
    _print(payload, args.json)
    return 0 if payload.get("ok") else 1


if __name__ == "__main__":
    raise SystemExit(main())
