"""Frames and a theme for the app being built, saved with each spec revision."""

import json
import re

MAX_FRAMES = 30
FONTS = ("system", "serif", "rounded", "mono")
COLOURS = ("page", "text", "primary", "accent", "line")
HEX = re.compile(r"#[0-9a-f]{6}")
FRAME_ID = re.compile(r"[a-z0-9-]{1,40}")


def _short(value, name: str, limit: int, *, required: bool = True) -> str:
    if not isinstance(value, str):
        raise TypeError(f"Give the {name} as text.")
    value = value.strip()
    if required and not value:
        raise ValueError(f"Add the {name}.")
    if len(value) > limit:
        raise ValueError(f"Keep the {name} under {limit} characters.")
    return value


def clean_frames(raw, criteria: dict[str, str]) -> tuple[dict, ...]:
    """Check each frame names a screen and links to criteria in this revision."""
    if not isinstance(raw, list) or len(raw) > MAX_FRAMES:
        raise ValueError(f"Keep to {MAX_FRAMES} frames or fewer.")
    frames, seen = [], set()
    for item in raw:
        if not isinstance(item, dict):
            raise TypeError("Give each frame a name, criteria, and lines.")
        name = _short(item.get("name"), "frame name", 80)
        key = item.get("id")
        if not isinstance(key, str) or not FRAME_ID.fullmatch(key) or key in seen:
            raise ValueError(f"Give the frame {name} its own ID.")
        seen.add(key)
        links = item.get("criteria")
        if not isinstance(links, list) or not links:
            raise ValueError(f"Link the frame {name} to at least one criterion.")
        for link in links:
            if link not in criteria:
                raise ValueError(
                    f"The frame {name} links to {link}, which is not in the criteria."
                    " Change the frame or the criteria."
                )
        lines = _short(item.get("lines", ""), "frame lines", 4_000, required=False)
        ordered = sorted(set(links), key=lambda link: int(link[3:]))
        frame = {"id": key, "name": name, "criteria": ordered, "lines": lines}
        flow = _short(item.get("flow", ""), "flow name", 80, required=False)
        if flow:
            frame["flow"] = flow
        if "x" in item or "y" in item:
            for axis in ("x", "y"):
                coordinate = item.get(axis)
                if type(coordinate) is not int or not 0 <= coordinate <= 6000:
                    raise ValueError("Keep frame coordinates from 0 to 6000.")
                frame[axis] = coordinate
        frames.append(frame)
    return tuple(frames)


def clean_theme(raw) -> dict | None:
    """Check a theme's colours, type, and corners. No theme is allowed."""
    if raw is None:
        return None
    if not isinstance(raw, dict):
        raise TypeError("Give the theme as colours, type, and corners.")
    theme = {
        "name": _short(raw.get("name"), "theme name", 80),
        "source": _short(raw.get("source", ""), "theme source", 200, required=False),
    }
    for colour in COLOURS:
        value = raw.get(colour)
        if not isinstance(value, str) or not HEX.fullmatch(value.lower()):
            raise ValueError(f"Give the theme's {colour} colour as #rrggbb.")
        theme[colour] = value.lower()
    if raw.get("font") not in FONTS:
        raise ValueError(f"Choose the theme's type from {', '.join(FONTS)}.")
    corners = raw.get("corners")
    if (
        not isinstance(corners, int)
        or isinstance(corners, bool)
        or not 0 <= corners <= 24
    ):
        raise ValueError("Give the theme's corners from 0 to 24 pixels.")
    theme.update(font=raw["font"], corners=corners)
    return theme


def changed_criteria(old_frames, new_frames, old_theme, new_theme) -> set[str]:
    """The criteria whose frames, or the look of them, would change."""

    def linked(frames) -> dict[str, list[str]]:
        result: dict[str, list[str]] = {}
        positions: dict[str, int] = {}
        for frame in frames:
            content = {
                key: value for key, value in frame.items() if key not in ("x", "y")
            }
            flow = frame.get("flow", "")
            if flow:
                positions[flow] = positions.get(flow, 0) + 1
                content["step"] = positions[flow]
            for link in frame["criteria"]:
                result.setdefault(link, []).append(json.dumps(content, sort_keys=True))
        return {link: sorted(texts) for link, texts in result.items()}

    before, after = linked(old_frames), linked(new_frames)
    changed = {
        link for link in {*before, *after} if before.get(link) != after.get(link)
    }
    if old_theme != new_theme:
        changed |= {*before, *after}
    return changed


def frames_brief(frames, theme, criteria: tuple[str, ...]) -> list[str]:
    """Describe the frames for these criteria, and the theme, to an agent."""
    rows = []
    positions: dict[str, int] = {}
    for frame in frames:
        flow = frame.get("flow", "")
        if flow:
            positions[flow] = positions.get(flow, 0) + 1
        if set(frame["criteria"]) & set(criteria):
            links = ", ".join(frame["criteria"])
            body = frame["lines"] or "(No layout yet. Only the screen's name is set.)"
            step = f"Flow: {flow}, step {positions[flow]}\n" if flow else ""
            rows.append(f"{step}Screen: {frame['name']} ({links})\n{body}")
    if rows and theme:
        colours = ", ".join(f"{colour} {theme[colour]}" for colour in COLOURS)
        rows.append(
            f"Theme: {theme['name']}. Colours: {colours}. Type: {theme['font']}."
            f" Corners: {theme['corners']} px."
        )
    if rows:
        rows.insert(
            0,
            "Lines starting # are headings, [text] is a button, 'Label: value' is a"
            " field, '- item | detail' is a list row, '! text' is a notice.",
        )
    return rows


def _theme(name, source, page, text, primary, accent, line, font, corners) -> dict:
    return {
        "name": name,
        "source": source,
        "page": page,
        "text": text,
        "primary": primary,
        "accent": accent,
        "line": line,
        "font": font,
        "corners": corners,
    }


STARTERS = (
    _theme(
        "Paper", "", "#fbfaf7", "#1f1d1a", "#2f5bd3", "#e0a526", "#ddd8cf", "system", 8
    ),
    _theme(
        "Harbour",
        "",
        "#f2f6f8",
        "#13232e",
        "#0f6e8c",
        "#e2603f",
        "#c9d6dd",
        "rounded",
        14,
    ),
    _theme(
        "Citrus",
        "",
        "#fffbea",
        "#2b2410",
        "#c2410c",
        "#3f8f3a",
        "#ece2bd",
        "rounded",
        18,
    ),
    _theme(
        "Night", "", "#14161c", "#eceef3", "#7aa2ff", "#f2b84b", "#2c313d", "system", 10
    ),
)

# Words in a description, and the look each one suggests.
FEELINGS = (
    (
        ("warm", "cosy", "cozy", "friendly", "market"),
        _theme(
            "Warm",
            "",
            "#fdf6ee",
            "#2e1f14",
            "#c2532b",
            "#5f8f3e",
            "#ecdcc9",
            "rounded",
            12,
        ),
    ),
    (
        ("calm", "quiet", "soft", "gentle", "relaxed"),
        _theme(
            "Calm",
            "",
            "#f4f6f5",
            "#1e2a28",
            "#3c7a6e",
            "#9b7bb8",
            "#d5dedb",
            "system",
            16,
        ),
    ),
    (
        ("playful", "fun", "bold", "bright", "magnet"),
        _theme(
            "Playful",
            "",
            "#fff8f0",
            "#1b1530",
            "#e23d6d",
            "#2f7de1",
            "#f1dccb",
            "rounded",
            20,
        ),
    ),
    (
        ("dark", "night", "moody", "evening"),
        _theme(
            "Dark",
            "",
            "#121418",
            "#ebedf0",
            "#5fb3a1",
            "#e8a23b",
            "#2a2e36",
            "system",
            10,
        ),
    ),
    (
        ("nature", "forest", "trail", "outdoor", "green"),
        _theme(
            "Forest",
            "",
            "#f3f5ee",
            "#1c2617",
            "#3d6b2f",
            "#b86b2c",
            "#d4dccb",
            "serif",
            8,
        ),
    ),
    (
        ("ocean", "sea", "water", "blue", "fresh"),
        _theme(
            "Ocean",
            "",
            "#f1f7fb",
            "#0f2233",
            "#1565a8",
            "#18a39a",
            "#c8dcea",
            "system",
            12,
        ),
    ),
    (
        ("minimal", "clean", "simple", "plain", "serious"),
        _theme(
            "Minimal",
            "",
            "#ffffff",
            "#111111",
            "#111111",
            "#6b6b6b",
            "#e4e4e4",
            "system",
            4,
        ),
    ),
    (
        ("elegant", "classic", "formal", "luxury", "editorial"),
        _theme(
            "Classic",
            "",
            "#faf8f4",
            "#211d18",
            "#6b2d3c",
            "#a88a4a",
            "#e2dbd0",
            "serif",
            2,
        ),
    ),
    (
        ("retro", "vintage", "print", "zine"),
        _theme(
            "Retro",
            "",
            "#f6efe0",
            "#2a2118",
            "#d9502f",
            "#2a6f8f",
            "#e3d6bd",
            "mono",
            6,
        ),
    ),
)


def described_themes(description: str) -> tuple[list[dict], str]:
    """Pick looks from words in a description, and say which words were used."""
    words = set(re.findall(r"[a-z]+", description.lower()))
    found, used = [], []
    for keys, theme in FEELINGS:
        matched = sorted(words & set(keys))
        if matched:
            used += matched
            source = f'From a description: "{", ".join(matched)}"'
            found.append({**theme, "source": source})
    if not found:
        return [], "No words matched a look. Try words such as warm, calm, or bold."
    return found[:3], f"Matched {', '.join(used)}."
