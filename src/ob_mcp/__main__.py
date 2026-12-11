"""Allow `python -m ob_mcp` as an alternative to the `ob-mcp` console script."""

from .server import main

if __name__ == "__main__":
    main()
