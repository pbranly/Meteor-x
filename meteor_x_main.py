"""PyInstaller entry point for the METEOR-X desktop application."""

def main():
    from meteorrx.gui import main as gui_main

    return gui_main()


if __name__ == "__main__":
    raise SystemExit(main())
