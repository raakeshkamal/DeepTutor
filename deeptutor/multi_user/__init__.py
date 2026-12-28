"""Single-user local workspace helpers.

DeepTutor on this branch has one local user (the implicit local admin). The
modules here keep the small names the rest of the code imports: the identity
model, path resolution for the data tree, and the KB/model access helpers.
"""

from .models import CurrentUser, UserScope

__all__ = ["CurrentUser", "UserScope"]
