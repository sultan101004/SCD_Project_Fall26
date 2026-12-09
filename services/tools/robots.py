"""Conservative robots.txt handling for fixed upstream API origins."""

import math
import re
from dataclasses import dataclass


@dataclass(frozen=True)
class RobotsPolicy:
    rules: tuple[tuple[str, bool], ...] = ()
    delay: float = 0.0
    blocked: bool = False

    @classmethod
    def parse(cls, text: str, user_agent: str) -> "RobotsPolicy":
        groups: list[tuple[list[str], list[tuple[str, bool]], float]] = []
        agents: list[str] = []
        rules: list[tuple[str, bool]] = []
        delay = 0.0
        started_rules = False
        for line in text.lstrip("\ufeff").splitlines():
            key, sep, value = line.split("#", 1)[0].partition(":")
            if not sep:
                continue
            key, value = key.strip().lower(), value.strip()
            if key == "user-agent":
                if agents and started_rules:
                    groups.append((agents, rules, delay))
                    agents, rules, delay, started_rules = [], [], 0.0, False
                agents.append(value.lower())
            elif agents and key in ("allow", "disallow", "crawl-delay"):
                started_rules = True
                if key == "crawl-delay":
                    try:
                        seconds = float(value)
                    except ValueError:
                        continue
                    if math.isfinite(seconds) and seconds > 0:
                        delay = max(delay, seconds)
                elif value.startswith("/"):
                    rules.append((value, key == "allow"))
        if agents:
            groups.append((agents, rules, delay))
        agent = user_agent.lower()
        active = [group for group in groups if agent in group[0]]
        if not active:
            active = [group for group in groups if "*" in group[0]]
        return cls(
            rules=tuple(rule for _, group_rules, _ in active for rule in group_rules),
            delay=max((group_delay for _, _, group_delay in active), default=0.0),
        )

    def allows(self, path: str) -> bool:
        if self.blocked:
            return False
        matches: list[tuple[int, bool]] = []
        for rule, allowed in self.rules:
            pattern = rule.removesuffix("$")
            expression = re.escape(pattern).replace(r"\*", ".*")
            if rule.endswith("$"):
                expression += "$"
            if re.match(expression, path):
                matches.append((len(pattern.replace("*", "")), allowed))
        return max(matches, default=(0, True))[1]
