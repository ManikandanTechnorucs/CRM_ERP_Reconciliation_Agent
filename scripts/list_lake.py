"""Read-only listing of the Data Lake container. Prints paths only."""

from __future__ import annotations

import os
from collections import Counter

from dotenv import load_dotenv

load_dotenv()


def main() -> None:
    from azure.storage.filedatalake import DataLakeServiceClient

    connection = os.environ["AZURE_STORAGE_CONNECTION_STRING"]
    container = os.environ.get("DATA_LAKE_CONTAINER", "synapsecontainer")
    service = DataLakeServiceClient.from_connection_string(connection)
    filesystem = service.get_file_system_client(container)
    extensions: Counter[str] = Counter()
    samples: list[str] = []
    scanned = 0
    for item in filesystem.get_paths(recursive=True):
        scanned += 1
        name = str(item.name)
        if len(samples) < 100:
            kind = "dir" if item.is_directory else "file"
            samples.append(f"{kind}\t{name}")
        if not item.is_directory:
            extension = name.rsplit(".", 1)[-1].lower() if "." in name.split("/")[-1] else "(none)"
            extensions[extension] += 1
        if scanned >= 400:
            break
    print(f"SCANNED {scanned}")
    print("EXTENSIONS " + ", ".join(f"{key}:{value}" for key, value in extensions.most_common()))
    print("\n".join(samples))


if __name__ == "__main__":
    main()
