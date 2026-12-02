"""PydanticAI runtime for the reworked mastery tutor.

Nothing imports this package from the live capability yet. The streaming
adapter and its offline tests must pass before the old loop is replaced.
"""

from deeptutor.capabilities.mastery.pydantic_runtime.factory import (
    AgentFactory,
    AgentRole,
    GatewaySettings,
    RunBudget,
    resolved_session_header,
)
from deeptutor.capabilities.mastery.pydantic_runtime.streaming import (
    StreamRunOutcome,
    stream_agent_run,
)
from deeptutor.capabilities.mastery.pydantic_runtime.delegation import (
    ForceFirstToolCall,
    StudyAssessment,
    attach_study_assessor,
)

__all__ = [
    "AgentFactory",
    "AgentRole",
    "GatewaySettings",
    "RunBudget",
    "ForceFirstToolCall",
    "StreamRunOutcome",
    "StudyAssessment",
    "attach_study_assessor",
    "resolved_session_header",
    "stream_agent_run",
]
