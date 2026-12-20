import re
from typing import Optional

from config import AppConfig, ServerConfig, get_config


class ServerResolutionError(ValueError):
    """Raised when a target server cannot be resolved or is ambiguous."""


def _normalize_text(text: str) -> str:
    """Lowercase and normalize hyphens/underscores/whitespace for matching."""
    cleaned = re.sub(r"[-_]+", " ", text.lower())
    return " ".join(cleaned.split())


def _contains_phrase(normalized_query: str, phrase: str) -> bool:
    norm_phrase = _normalize_text(phrase)
    if not norm_phrase:
        return False
    pattern = rf"(?<![a-z0-9]){re.escape(norm_phrase)}(?![a-z0-9])"
    return re.search(pattern, normalized_query) is not None


def format_available_servers(config: AppConfig) -> str:
    """Return a human-readable summary of configured servers."""
    if not config.servers:
        return "No servers configured."
    lines = []
    for srv in config.servers:
        idx = f"[{srv.index}] " if srv.index is not None else ""
        aliases = f" (aliases: {', '.join(srv.aliases)})" if srv.aliases else ""
        lines.append(
            f"  - {idx}{srv.name} -> {srv.host}:{srv.port} "
            f"[env={srv.environment}]{aliases}"
        )
    return "\n".join(lines)


def _match_by_explicit_target(target: str, config: AppConfig) -> ServerConfig:
    target_norm = _normalize_text(target)

    # Check numeric index like "2" or "server 2"
    num_match = re.fullmatch(r"(?:server\s*#?|node\s*#?|host\s*#?)?(\d+)", target_norm)
    if num_match:
        idx = int(num_match.group(1))
        for srv in config.servers:
            if srv.index == idx:
                return srv

    for srv in config.servers:
        if _normalize_text(srv.name) == target_norm or srv.host.lower() == target.strip().lower():
            return srv
        for alias in srv.aliases:
            if _normalize_text(alias) == target_norm:
                return srv

    raise ServerResolutionError(
        f"Unknown server '{target}'. Available servers:\n"
        f"{format_available_servers(config)}"
    )


def resolve_server(
    question: str,
    config: Optional[AppConfig] = None,
    explicit_target: Optional[str] = None,
) -> ServerConfig:
    """Resolve a target ServerConfig from an explicit flag or natural language query."""
    cfg = config or get_config()
    if not cfg.servers:
        raise ServerResolutionError("No servers are configured in the inventory.")

    if explicit_target:
        return _match_by_explicit_target(explicit_target, cfg)

    normalized_query = _normalize_text(question or "")

    # 1. Check explicit numbered server references: "server 2", "server #2", "node 2", "host 2"
    index_match = re.search(
        r"\b(?:server|node|host)\s*#?\s*(\d+)\b", normalized_query
    )
    if index_match:
        requested_idx = int(index_match.group(1))
        for srv in cfg.servers:
            if srv.index == requested_idx:
                return srv
        raise ServerResolutionError(
            f"Server #{requested_idx} was requested, but no server with index "
            f"{requested_idx} is configured.\nAvailable servers:\n"
            f"{format_available_servers(cfg)}"
        )

    # 2. Match by server name, host IP/hostname, or aliases (longest phrase first).
    candidates = []
    for srv in cfg.servers:
        phrases = [srv.name, srv.host] + list(srv.aliases)
        # Also allow "<base> server" if name is "<base>-server"
        base_name = _normalize_text(srv.name)
        if base_name.endswith(" server"):
            phrases.append(base_name)
        for phrase in phrases:
            if phrase and _contains_phrase(normalized_query, phrase):
                candidates.append((len(_normalize_text(phrase)), srv))

    if candidates:
        candidates.sort(key=lambda item: item[0], reverse=True)
        best_len = candidates[0][0]
        top_matches = []
        seen_names = set()
        for length, srv in candidates:
            if length == best_len and srv.name not in seen_names:
                top_matches.append(srv)
                seen_names.add(srv.name)
        if len(top_matches) > 1:
            names = ", ".join(s.name for s in top_matches)
            raise ServerResolutionError(
                f"Ambiguous server reference in query (matched: {names}). "
                "Please specify the exact server name or use --server."
            )
        return top_matches[0]

    # 3. Fallback to configured default_server or first server.
    if cfg.default_server:
        for srv in cfg.servers:
            if srv.name == cfg.default_server:
                return srv
    return cfg.servers[0]
