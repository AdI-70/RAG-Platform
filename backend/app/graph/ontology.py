"""The deliberately small ontology used by the document knowledge graph."""

from enum import StrEnum


class EntityType(StrEnum):
    SERVICE = "SERVICE"
    COMPONENT = "COMPONENT"
    API_ENDPOINT = "API_ENDPOINT"
    CONFIGURATION = "CONFIGURATION"
    DATABASE = "DATABASE"
    TOOL = "TOOL"
    PROCEDURE = "PROCEDURE"


class RelationshipType(StrEnum):
    DEPENDS_ON = "DEPENDS_ON"
    CALLS = "CALLS"
    CONFIGURES = "CONFIGURES"
    CONNECTS_TO = "CONNECTS_TO"
    USES = "USES"
    DEPLOYS = "DEPLOYS"
    MONITORS = "MONITORS"
    AUTHENTICATES_WITH = "AUTHENTICATES_WITH"
    MITIGATES = "MITIGATES"
    TRIGGERS = "TRIGGERS"
    DOCUMENTS = "DOCUMENTS"


ENTITY_TYPES = tuple(item.value for item in EntityType)
RELATIONSHIP_TYPES = tuple(item.value for item in RelationshipType)
