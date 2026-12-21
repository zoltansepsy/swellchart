import os

import uvicorn


def main() -> None:
    uvicorn.run(
        "swellchart.api.app:app",
        host=os.environ.get("HOST", "0.0.0.0"),  # noqa: S104 - binds inside a container
        port=int(os.environ.get("PORT", "8000")),
        proxy_headers=True,
    )


if __name__ == "__main__":
    main()
