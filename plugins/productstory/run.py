"""Command line entry point. Nothing is downloaded or launched on import."""

if __name__ == "__main__":
    from engine.cli import main

    raise SystemExit(main())
