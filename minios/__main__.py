"""Entry point: python3 -m minios [--script FILE] [--seed N] [probe]"""
import argparse

from .shell import Shell


def main():
    parser = argparse.ArgumentParser(prog="python3 -m minios",
                                     description="MiniOS operating-system simulator")
    parser.add_argument("--script", help="run commands from this file, then exit")
    parser.add_argument("--seed", type=int, default=None, help="random seed")
    parser.add_argument("mode", nargs="?", choices=["probe"],
                        help="'probe' runs the Ubuntu validation experiment (M5)")
    args = parser.parse_args()

    if args.mode == "probe":
        from . import probe
        probe.main()
        return

    shell = Shell(seed=args.seed)
    if args.script:
        shell.run_script(args.script)
    else:
        print("MiniOS shell. Type help for commands.")
        shell.repl()


if __name__ == "__main__":
    main()
