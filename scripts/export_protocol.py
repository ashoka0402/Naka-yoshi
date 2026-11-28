import json
from pathlib import Path

from services.room.protocol import CLIENT_EVENT

path = Path(__file__).resolve().parents[1] / "packages/protocol/client.schema.json"
path.parent.mkdir(parents=True, exist_ok=True)
schema = CLIENT_EVENT.json_schema()
schema["title"] = "RoomClientEvent"
path.write_text(json.dumps(schema, indent=2) + "\n")
print(path.relative_to(path.parents[2]))
