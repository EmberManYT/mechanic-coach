"""Train the current assistant and open it in Rasa Inspector."""
import argparse
import os
from pathlib import Path
import subprocess
import sys

from dotenv import load_dotenv

MODEL = "mechanic-coach"


def rasa_commands(root, *, skip_train=False, port=None):
    """The `rasa` invocations to run, in order: train (unless skipped), then inspect."""
    rasa = [sys.executable, "-m", "rasa"]
    commands = [] if skip_train else [[*rasa, "train", "--fixed-model-name", MODEL]]
    # `run --inspect` (not `inspect`) so the REST channel exists for Simulation & Evaluation as well.
    inspect = [*rasa, "run", "--inspect", "--model", str(root / "models" / f"{MODEL}.tar.gz"),
               "--endpoints", "endpoints.yml", "--credentials", "credentials.yml", "--interface", "127.0.0.1"]
    if port:
        inspect += ["--port", str(port)]
    return [*commands, inspect]


def main(argv=None):
    parser = argparse.ArgumentParser(description="Mechanic coach: train, then chat in Rasa Inspector")
    parser.add_argument("--offline", action="store_true", help="Built-in wording only: no OpenAI, no Wikipedia")
    parser.add_argument("--skip-train", action="store_true", help="Use the existing model")
    parser.add_argument("--port", type=int, help="Inspector port (Rasa's default is 5005)")
    args = parser.parse_args(argv)
    root = Path(__file__).resolve().parents[2]
    load_dotenv(root / ".env")
    if args.offline:
        os.environ["MECHANIC_COACH_OFFLINE"] = "1"
    if not os.getenv("RASA_LICENSE"):
        raise SystemExit("RASA_LICENSE is missing. Set it in your shell or in the project's .env file.")
    offline = os.getenv("MECHANIC_COACH_OFFLINE") == "1"
    ai = "OFF" if offline or not os.getenv("OPENAI_API_KEY") else f"on ({os.getenv('OPENAI_MODEL', 'gpt-4.1-mini')})"
    print(f"OpenAI: {ai}; Wikipedia: {'OFF' if offline else 'on'}. Inspector opens in your browser; Ctrl-C stops it.", flush=True)
    if args.skip_train and not (root / "models" / f"{MODEL}.tar.gz").exists():
        raise SystemExit("No trained model yet. Run without --skip-train first.")
    if not args.skip_train and not os.getenv("OPENAI_API_KEY"):
        # Training embeds docs/ for the EnterpriseSearchPolicy, even with --offline (which only affects the actions).
        raise SystemExit("OPENAI_API_KEY is missing. Training embeds the glossary in docs/ with OpenAI embeddings; "
                         "set the key in your shell or .env, or run with --skip-train to reuse the existing model.")
    for command in rasa_commands(root, skip_train=args.skip_train, port=args.port):
        result = subprocess.run(command, cwd=root)
        if result.returncode:
            raise SystemExit(result.returncode)
