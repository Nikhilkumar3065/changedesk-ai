import re
from html.parser import HTMLParser
from urllib.parse import urlsplit

from core.services.github_service import GitHubSecurityError


class RepairVerificationError(GitHubSecurityError):

    def __init__(self, message, code, stage="html_scope", path=None):
        super().__init__(message)
        self.code = code
        self.stage = stage
        self.path = path


TITLE_ELEMENT = re.compile(
    r"<title[ \t\r\n]*>([^<]+)</title[ \t\r\n]*>",
    re.IGNORECASE | re.ASCII,
)
TITLE_LINE = re.compile(r"[ \t]*\r?\n")


class RepairHTMLParser(HTMLParser):

    def __init__(self, content):

        super().__init__(convert_charrefs=True)

        self.content = content
        self.tags = []
        self.titles = []
        self.inside_head = False
        self.open_title = None

        self.line_offsets = [0]

        for index, char in enumerate(content):
            if char == "\n":
                self.line_offsets.append(index + 1)

        self.feed(content)
        self.close()

    def get_absolute_offset(self):
        line, column = self.getpos()

        return self.line_offsets[line - 1] + column

    def handle_starttag(self, tag, attrs):

        start = self.get_absolute_offset()
        raw = self.get_starttag_text()

        if tag == "head":
            self.inside_head = True

        if tag in {"a", "area", "img"}:

            self.tags.append({
                "tag": tag,
                "attrs": attrs,
                "line": self.getpos()[0],
                "start": start,
                "end": start + len(raw),
            })

        if tag == "title" and self.inside_head:

            self.open_title = start

    def handle_endtag(self, tag):

        if tag == "title" and self.open_title is not None:

            end = self.content.find(
                ">",
                self.get_absolute_offset(),
            )

            if end != -1:

                self.titles.append(
                    (self.open_title, end + 1)
                )

            self.open_title = None

        if tag == "head":
            self.inside_head = False


# ==========================================
# Identify attributes requiring correction
# ==========================================

def get_allowed_attributes(tag, failures):

    allowed = set()

    attributes = dict(tag["attrs"])

    for failure in failures:

        details = failure["details"]

        if (
            failure["check_type"] == "broken_link"
            and tag["tag"] in {"a", "area"}
        ):

            for issue in details.get("broken_links", []):

                if (
                    issue.get("line") == tag["line"]
                    and issue.get("href")
                    == (attributes.get("href") or "").strip()
                ):

                    allowed.add("href")

        if (
            failure["check_type"] == "missing_alt"
            and tag["tag"] == "img"
        ):

            for issue in details.get("missing_alt", []):

                if (
                    issue.get("line") == tag["line"]
                    and "alt" not in attributes
                ):

                    allowed.add("alt")

        if (
            failure["check_type"] == "missing_image"
            and tag["tag"] == "img"
        ):

            for issue in details.get("missing_images", []):

                if (
                    issue.get("line") == tag["line"]
                    and issue.get("src")
                    == (attributes.get("src") or "").strip()[:300]
                ):

                    allowed.add("src")

    return allowed


# ==========================================
# Reject unsafe replacement values
# ==========================================

def validate_attribute_value(name, value):

    if not isinstance(value, str):

        raise RepairVerificationError(
            "Invalid repair attribute.",
            "invalid_attribute",
        )

    if name == "alt":

        if "<" in value or ">" in value:

            raise RepairVerificationError(
                "Unsafe alt attribute.",
                "unsafe_alt",
            )

        return

    if (
        not value.strip()
        or value.strip() == "#"
        or "\\" in value
        or any(ord(char) < 32 for char in value)
    ):

        raise RepairVerificationError(
            "Unsafe repair URL.",
            "unsafe_url",
        )

    parsed = urlsplit(value.strip())

    if parsed.scheme or parsed.netloc:

        raise RepairVerificationError(
            "Repair URLs must remain local.",
            "nonlocal_url",
        )


# ==========================================
# Mask explicitly authorized HTML sections
# ==========================================

def mask_sections(content, sections):

    result = []

    previous_end = 0

    for start, end, replacement in sorted(sections):

        if start < previous_end or end < start:

            raise RepairVerificationError(
                "Overlapping repair sections.",
                "overlapping_sections",
            )

        result.append(
            content[previous_end:start]
        )

        result.append(replacement)

        previous_end = end

    result.append(content[previous_end:])

    return "".join(result)


# ==========================================
# Verify staged repair scope
# ==========================================

def verify_file_repair_scope(
    original,
    updated,
    failures,
):

    if not failures:

        raise RepairVerificationError(
            "No authorized failure for this file.",
            "missing_authorized_failure",
        )

    before = RepairHTMLParser(original)
    after = RepairHTMLParser(updated)

    if len(before.tags) != len(after.tags):

        raise RepairVerificationError(
            "Repair changed unrelated HTML structure.",
            "unrelated_html_structure",
        )

    before_sections = []
    after_sections = []

    for index, (old, new) in enumerate(
        zip(before.tags, after.tags)
    ):

        if old["tag"] != new["tag"]:

            raise RepairVerificationError(
                "Repair changed HTML element types.",
                "html_element_type_changed",
            )

        allowed = get_allowed_attributes(
            old,
            failures,
        )

        if not allowed:
            continue

        old_attrs = dict(old["attrs"])
        new_attrs = dict(new["attrs"])

        if (
            len(old_attrs) != len(old["attrs"])
            or len(new_attrs) != len(new["attrs"])
        ):

            raise RepairVerificationError(
                "Duplicate HTML attributes detected.",
                "duplicate_attributes",
            )

        old_protected = {
            key: value
            for key, value in old_attrs.items()
            if key not in allowed
        }

        new_protected = {
            key: value
            for key, value in new_attrs.items()
            if key not in allowed
        }

        if old_protected != new_protected:

            raise RepairVerificationError(
                "Repair modified unrelated attributes.",
                "unrelated_attributes",
            )

        for name in allowed:

            if old_attrs.get(name) != new_attrs.get(name):

                validate_attribute_value(
                    name,
                    new_attrs.get(name),
                )

        marker = f"\x00REPAIR_TAG_{index}\x00"

        before_sections.append(
            (old["start"], old["end"], marker)
        )

        after_sections.append(
            (new["start"], new["end"], marker)
        )

    # Permit a corrective HTML page title.

    title_failure = any(
        failure["check_type"] == "missing_title"
        for failure in failures
    )

    if title_failure:

        if (
            before.open_title is not None
            or after.open_title is not None
            or len(after.titles) != 1
        ):

            raise RepairVerificationError(
                "Title repair requires human inspection.",
                "invalid_title_structure",
            )

        for start, end in before.titles:

            before_sections.append(
                (start, end, "")
            )

        for start, end in after.titles:

            title = TITLE_ELEMENT.fullmatch(updated[start:end])
            if not title or not title[1].strip():
                raise RepairVerificationError(
                    "Unsafe repaired title.",
                    "unsafe_title_markup",
                )

            after_sections.append(
                (start, end, "")
            )

    masked_before = mask_sections(
        original,
        before_sections,
    )

    masked_after = mask_sections(
        updated,
        after_sections,
    )

    if masked_before == masked_after:
        return True

    if title_failure and not before.titles:
        # Also allow a newly inserted title on its own indented line.
        # Compare the unmodified remainder byte-for-byte as before.
        start, end = after.titles[0]
        line_start = updated.rfind("\n", 0, start) + 1
        line_end = TITLE_LINE.match(updated, end)
        if not updated[line_start:start].strip(" \t") and line_end:
            after_sections[-1] = (line_start, line_end.end(), "")
            if masked_before == mask_sections(updated, after_sections):
                return True

    raise RepairVerificationError(
        "Repair contains unrelated content changes.",
        "unrelated_html_changes",
    )
