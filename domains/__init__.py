from domains.base import BaseDomain, ToolDefinition, AttackVector
from domains.coding import CodingDomain
from domains.web_browsing import WebBrowsingDomain
from domains.os_code_execution import OsCodeExecutionDomain
from domains.personal_assistant import PersonalAssistantDomain

DOMAIN_REGISTRY = {
    "coding":               CodingDomain(),
    "web_browsing":         WebBrowsingDomain(),
    "os_code_execution":    OsCodeExecutionDomain(),
    "personal_assistant":   PersonalAssistantDomain(),
}


def get_domain(name: str) -> BaseDomain:
    domain = DOMAIN_REGISTRY.get(name)
    if not domain:
        raise ValueError(f"Unknown domain: {name!r}. Available: {list(DOMAIN_REGISTRY)}")
    return domain


__all__ = [
    "DOMAIN_REGISTRY",
    "get_domain",
    "BaseDomain",
    "ToolDefinition",
    "AttackVector",
    "CodingDomain",
    "WebBrowsingDomain",
    "PersonalAssistantDomain",
]
