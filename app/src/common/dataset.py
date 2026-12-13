"""Read the shared YAML documents used by computation workers."""

from pathlib import Path

import yaml
from yaml.nodes import MappingNode


DATASET_PATH = Path(__file__).resolve().parents[3] / "dataset"


class _UniqueKeyLoader(yaml.SafeLoader):
    def construct_mapping(self, node: MappingNode, deep: bool = False) -> dict[object, object]:
        self.flatten_mapping(node)
        result: dict[object, object] = {}
        for key_node, value_node in node.value:
            key = self.construct_object(key_node, deep=deep)
            try:
                if key in result:
                    raise ValueError(f"Duplicate YAML key: {key!r}.")
                result[key] = self.construct_object(value_node, deep=deep)
            except TypeError as error:
                raise ValueError("YAML mapping keys must be scalar values.") from error
        return result


def load_document(path: Path) -> dict[object, object]:
    try:
        document = yaml.load(path.read_bytes(), Loader=_UniqueKeyLoader)
    except (yaml.YAMLError, ValueError) as error:
        raise ValueError(f"Invalid YAML in {path}: {error}") from error
    if not isinstance(document, dict):
        raise ValueError(f"{path} must contain a YAML mapping.")
    return document
