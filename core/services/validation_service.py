from pathlib import Path
from html.parser import HTMLParser
from urllib.parse import urljoin, urlsplit, unquote

from django.db import transaction

from core.models import (
    AIRun,
    ClientSite,
    CheckResult,
)
from core.services.external_links import ExternalLinkChecker, display_url

from core.services.preview_service import (
    create_website_snapshots,
)

from core.services.github_service import (
    GitHubSecurityError,
)


# ==========================================
# Parse HTML links and anchors
# ==========================================

class WebsiteHTMLParser(HTMLParser):

    def __init__(self):

        super().__init__(convert_charrefs=True)

        self.links = []
        self.anchors = set()
        self.images = []
        self.base_href = None

        # HTML title information
        self.titles = []
        self.inside_title = False
        self.current_title = []
        self.title_line = None
        self.svg_depth = 0

    def handle_starttag(self, tag, attrs):

        attributes = dict(attrs)

        # Collect element IDs.

        element_id = attributes.get("id")

        if element_id:
            self.anchors.add(element_id)

        # Collect named anchors.

        if tag == "a":

            anchor_name = attributes.get("name")

            if anchor_name:
                self.anchors.add(anchor_name)

        # Collect links.

        if tag in {"a", "area"}:

            href = attributes.get("href")

            if href is not None:

                self.links.append({
                    "href": href.strip(),
                    "line": self.getpos()[0],
                })

        # Collect base URL.

        if (
            tag == "base"
            and self.base_href is None
            and attributes.get("href") is not None
        ):
            self.base_href = attributes["href"]

        # Collect images.

        if tag == "img":

            self.images.append({
                "src": attributes.get("src") or "",
                "srcset": attributes.get("srcset") or "",
                "has_alt": "alt" in attributes,
                "alt": attributes.get("alt"),
                "line": self.getpos()[0],
            })

        # Track SVG elements so SVG titles
        # are not mistaken for HTML page titles.

        if tag == "svg":
            self.svg_depth += 1

        # Collect HTML title elements.

        if tag == "title" and self.svg_depth == 0:

            if self.inside_title:

                self.titles.append({
                    "text": "".join(
                        self.current_title
                    ).strip(),
                    "line": self.title_line,
                    "closed": False,
                })

            self.inside_title = True
            self.current_title = []
            self.title_line = self.getpos()[0]

    def handle_data(self, data):

        if self.inside_title:
            self.current_title.append(data)

    def handle_endtag(self, tag):

        if tag == "svg" and self.svg_depth > 0:
            self.svg_depth -= 1

        if (
            tag == "title"
            and self.inside_title
            and self.svg_depth == 0
        ):

            self.titles.append({
                "text": "".join(
                    self.current_title
                ).strip(),
                "line": self.title_line,
                "closed": True,
            })

            self.inside_title = False
            self.current_title = []
            self.title_line = None

    def close(self):

        super().close()

        if self.inside_title:

            self.titles.append({
                "text": "".join(
                    self.current_title
                ).strip(),
                "line": self.title_line,
                "closed": False,
            })

            self.inside_title = False# ==========================================
# Read an HTML page safely
# ==========================================

def parse_html_page(directory, page_path):

    root = Path(directory).resolve()

    target = (root / page_path).resolve()

    if not target.is_relative_to(root):
        raise ValueError("Unsafe HTML page path.")

    if not target.is_file():
        raise FileNotFoundError(page_path)

    parser = WebsiteHTMLParser()

    parser.feed(
        target.read_text(
            encoding="utf-8",
            errors="replace",
        )
    )

    parser.close()

    return parser


# ==========================================
# Broken-link validation
# ==========================================

def check_broken_links(
    directory,
    page_path,
    live_url,
    *,
    external_checker=None,
):

    root = Path(directory).resolve()
    external_checker = external_checker if external_checker is not None else ExternalLinkChecker()

    site_url = live_url.rstrip("/") + "/"

    site_parts = urlsplit(site_url)

    site_prefix = unquote(site_parts.path)

    available_files = {
        file.relative_to(root).as_posix()
        for file in root.rglob("*")
        if file.is_file()
    }

    broken_links = []
    skipped_links = []
    unverified_links = []
    checked_links = 0

    try:

        parser = parse_html_page(
            root,
            page_path,
        )

    except (OSError, ValueError):

        return {
            "status": "error",
            "details": {
                "message": "Unable to read HTML page.",
                "page_path": page_path,
            },
        }

    document_url = urljoin(
        site_url,
        page_path,
    )

    # Support HTML base href when present.

    if parser.base_href is not None:

        document_url = urljoin(
            document_url,
            parser.base_href,
        )

    anchor_cache = {
        page_path: parser.anchors
    }

    for link in parser.links:

        href = link["href"]

        try:

            original = urlsplit(href)

            if original.scheme.lower() in {
                "mailto",
                "tel",
                "sms",
                "javascript",
                "data",
            }:

                skipped_links.append({
                    **link,
                    "reason": "Unsupported or non-web link",
                })

                continue

            resolved_url = urljoin(
                document_url,
                href,
            )

            resolved = urlsplit(resolved_url)

        except ValueError:

            broken_links.append({
                **link,
                "href": display_url(href),
                "reason": "Invalid URL",
            })

            continue

        decoded_path = unquote(resolved.path)

        if resolved.scheme.lower() not in {"http", "https"}:

            skipped_links.append({
                **link,
                "href": display_url(href),
                "reason": "Unsupported or non-web link",
            })

            continue

        if (
            resolved.netloc.lower() != site_parts.netloc.lower()
            or ((original.scheme or original.netloc) and not decoded_path.startswith(site_prefix))
        ):
            status, reason = external_checker.check(resolved_url)
            detail = {**link, "href": display_url(resolved_url), "external": True, "status": status, "reason": reason}
            if status in {"passed", "broken"}:
                checked_links += 1
            if status == "broken":
                broken_links.append(detail)
            elif status != "passed":
                unverified_links.append(detail)
            continue

        if not decoded_path.startswith(site_prefix):

            checked_links += 1
            broken_links.append({
                **link,
                "reason": "Link points outside website root",
            })

            continue

        relative_path = decoded_path[
            len(site_prefix):
        ]

        checked_links += 1

        # Reject unsafe local paths.

        if (
            "\\" in relative_path
            or ":" in relative_path
            or "\x00" in relative_path
            or ".." in relative_path.split("/")
        ):

            broken_links.append({
                **link,
                "reason": "Unsafe relative path",
            })

            continue

        if (
            not relative_path
            or relative_path.endswith("/")
        ):

            relative_path += "index.html"

        elif (
            relative_path not in available_files
            and relative_path + "/index.html"
            in available_files
        ):

            relative_path += "/index.html"

        # Verify the destination file exists.

        if relative_path not in available_files:

            broken_links.append({
                **link,
                "target": relative_path,
                "reason": "Target file does not exist",
            })

            continue

        # Verify anchor references.

        fragment = unquote(resolved.fragment)

        if (
            fragment
            and fragment.lower() != "top"
            and relative_path.lower().endswith(
                (".html", ".htm")
            )
        ):

            if relative_path not in anchor_cache:

                try:

                    target_parser = parse_html_page(
                        root,
                        relative_path,
                    )

                    anchor_cache[relative_path] = (
                        target_parser.anchors
                    )

                except (OSError, ValueError):

                    broken_links.append({
                        **link,
                        "target": relative_path,
                        "reason": "Unable to inspect target page",
                    })

                    continue

            if fragment not in anchor_cache[relative_path]:

                broken_links.append({
                    **link,
                    "target": relative_path,
                    "reason": f"Anchor not found: #{fragment}",
                })

    status = "failed" if broken_links else "warning" if unverified_links else "passed"
    message = "Broken links detected." if broken_links else "All inspected links passed."
    if unverified_links:
        notice = f"{len(unverified_links)} external link(s) blocked or unverified."
        message = f"{message} {notice}" if broken_links else notice
    return {
        "status": status,
        "details": {
            "message": message,
            "page_path": page_path,
            "total_links": len(parser.links),
            "checked_links": checked_links,
            "broken_link_count": len(broken_links),
            "skipped_link_count": len(skipped_links),
            "broken_links": broken_links,
            "skipped_links": skipped_links,
            "unverified_links": unverified_links,
        },
    }


# ==========================================
# Identify pages requiring validation
# ==========================================

def get_validation_pages(context):

    paths = (
        set(context["target_pages"])
        | set(context["changed_files"])
    )

    return sorted(
        path
        for path in paths
        if path.lower().endswith(
            (".html", ".htm")
        )
    )


# ==========================================
# Run and store broken-link checks
# ==========================================

def run_broken_link_checks(
    workspace_id,
    run_id,
    attempt_number=1,
):

    if attempt_number < 1:
        raise ValueError("Invalid validation attempt.")

    with create_website_snapshots(
        workspace_id=workspace_id,
        run_id=run_id,
    ) as snapshots:

        context = snapshots["context"]

        site = ClientSite.objects.get(
            pk=context["site_id"],
            workspace_id=workspace_id,
            is_active=True,
        )

        pages = get_validation_pages(context)

        if not pages:
            raise ValueError(
                "No HTML pages found for validation."
            )

        results = []
        external_checker = ExternalLinkChecker()
        for page in pages:

            result = check_broken_links(
                directory=snapshots["after_directory"],
                page_path=page,
                live_url=site.live_url,
                external_checker=external_checker,
            )

            result["details"]["commit_sha"] = (
                context["head_commit_sha"]
            )

            results.append((page, result))

        saved_results = []

        with transaction.atomic():

            run = AIRun.objects.select_for_update().filter(
                pk=run_id,
                workspace_id=workspace_id,
                status="checking",
                change_request__workspace_id=workspace_id,
                change_request__status="checking",
                head_commit_sha=context["head_commit_sha"],
            ).first()

            if not run:

                raise GitHubSecurityError(
                    "Validation context changed."
                )

            for page, result in results:

                record, created = (
                    CheckResult.objects.get_or_create(
                        workspace_id=workspace_id,
                        ai_run=run,
                        page_path=page,
                        check_type="broken_link",
                        attempt_number=attempt_number,
                        defaults={
                            "status": result["status"],
                            "details": result["details"],
                        },
                    )
                )

                if not created and (
                    record.status != result["status"]
                    or record.details != result["details"]
                ):

                    raise ValueError(
                        "Validation result changed. "
                        "A new validation attempt is required."
                    )

                saved_results.append(record)

        return saved_results
# ==========================================
# Image alt and availability validation
# ==========================================

def check_images(directory, page_path, live_url, *, max_image_size_bytes=None):

    root = Path(directory).resolve()

    try:

        parser = parse_html_page(
            root,
            page_path,
        )

    except (OSError, ValueError):

        return {
            check_type: {
                "status": "error",
                "details": {
                    "page_path": page_path,
                    "message": "Unable to read HTML page.",
                },
            }
            for check_type in (
                "missing_alt",
                "missing_image",
            )
        }

    site_url = live_url.rstrip("/") + "/"
    site_parts = urlsplit(site_url)
    site_prefix = unquote(site_parts.path)

    document_url = urljoin(
        site_url,
        page_path,
    )

    if parser.base_href is not None:

        document_url = urljoin(
            document_url,
            parser.base_href,
        )

    available_files = {
        file.relative_to(root).as_posix()
        for file in root.rglob("*")
        if file.is_file()
    }

    missing_alt = []
    missing_images = []
    skipped_images = []
    large_images = []

    checked_images = 0
    empty_alt_count = 0

    for image in parser.images:

        src = image["src"].strip()

        image_info = {
            "src": src[:300],
            "line": image["line"],
        }

        # ----------------------------------
        # Check alt attribute
        # ----------------------------------

        if not image["has_alt"]:

            missing_alt.append({
                **image_info,
                "reason": "Missing alt attribute",
            })

        elif not (image["alt"] or "").strip():

            # Empty alt is permitted for
            # decorative images.

            empty_alt_count += 1

        # ----------------------------------
        # Check image source
        # ----------------------------------

        if not src:

            if image["srcset"].strip():

                skipped_images.append({
                    **image_info,
                    "reason": "Srcset-only image not inspected",
                })

                continue

            checked_images += 1

            missing_images.append({
                **image_info,
                "reason": "Missing or empty image source",
            })

            continue

        # Embedded images do not require
        # a separate local file.

        if src.lower().startswith("data:image/"):

            skipped_images.append({
                "src": "Embedded image",
                "line": image["line"],
                "reason": "Embedded image not inspected",
            })

            continue

        try:

            resolved_url = urljoin(
                document_url,
                src,
            )

            resolved = urlsplit(resolved_url)

        except ValueError:

            checked_images += 1

            missing_images.append({
                **image_info,
                "reason": "Invalid image URL",
            })

            continue

        if resolved.scheme.lower() not in {
            "http",
            "https",
        }:

            checked_images += 1

            missing_images.append({
                **image_info,
                "reason": "Unsupported image URL scheme",
            })

            continue

        # External images are not downloaded.

        if (
            resolved.netloc.lower()
            != site_parts.netloc.lower()
        ):

            skipped_images.append({
                **image_info,
                "reason": "External image not checked",
            })

            continue

        checked_images += 1

        decoded_path = unquote(resolved.path)

        if not decoded_path.startswith(site_prefix):

            missing_images.append({
                **image_info,
                "reason": "Image points outside website root",
            })

            continue

        relative_path = decoded_path[
            len(site_prefix):
        ]

        # Reject unsafe image paths.

        if (
            not relative_path
            or "\\" in relative_path
            or ":" in relative_path
            or "\x00" in relative_path
            or ".." in relative_path.split("/")
        ):

            missing_images.append({
                **image_info,
                "reason": "Unsafe image path",
            })

            continue

        # Verify the referenced file exists.

        if relative_path not in available_files:

            missing_images.append({
                **image_info,
                "target": relative_path,
                "reason": "Image file does not exist",
            })

            continue

        target = (root / relative_path).resolve()

        if not target.is_relative_to(root):

            missing_images.append({
                **image_info,
                "reason": "Image path escapes website root",
            })

            continue

        if target.suffix.lower() not in {
            ".png",
            ".jpg",
            ".jpeg",
            ".webp",
            ".gif",
            ".svg",
            ".ico",
            ".avif",
        }:

            missing_images.append({
                **image_info,
                "target": relative_path,
                "reason": "Unsupported image file type",
            })

            continue

        size_bytes = target.stat().st_size
        if size_bytes == 0:

            missing_images.append({
                **image_info,
                "target": relative_path,
                "reason": "Image file is empty",
            })
        if max_image_size_bytes is not None and size_bytes > max_image_size_bytes:
            large_images.append({
                "target": target.relative_to(root).as_posix(),
                "size_bytes": size_bytes,
            })

    # ======================================
    # Prepare validation results
    # ======================================

    results = {

        "missing_alt": {

            "status": (
                "failed" if missing_alt else "passed"
            ),

            "details": {

                "page_path": page_path,

                "message": (
                    "Missing alt attributes detected."
                    if missing_alt
                    else "All images contain alt attributes."
                ),

                "total_images": len(parser.images),

                "missing_alt_count": len(missing_alt),

                "empty_alt_count": empty_alt_count,

                "missing_alt": missing_alt,

            },
        },

        "missing_image": {

            "status": (
                "failed" if missing_images else "passed"
            ),

            "details": {

                "page_path": page_path,

                "message": (
                    "Invalid image references detected."
                    if missing_images
                    else "All inspected image references passed."
                ),

                "total_images": len(parser.images),

                "checked_images": checked_images,

                "missing_image_count": len(
                    missing_images
                ),

                "skipped_image_count": len(
                    skipped_images
                ),

                "missing_images": missing_images,

                "skipped_images": skipped_images,

            },
        },
    }


    if max_image_size_bytes is not None:
        results["large_image"] = {
            "status": "failed" if large_images else "passed",
            "details": {
                "page_path": page_path,
                "max_image_size_bytes": max_image_size_bytes,
                "large_images": large_images,
            },
        }
    return results


# ==========================================
# Run and store image validation
# ==========================================

def run_image_checks(
    workspace_id,
    run_id,
    attempt_number=1,
):

    if attempt_number < 1:

        raise ValueError(
            "Invalid validation attempt."
        )

    with create_website_snapshots(
        workspace_id=workspace_id,
        run_id=run_id,
    ) as snapshots:

        context = snapshots["context"]

        site = ClientSite.objects.get(
            pk=context["site_id"],
            workspace_id=workspace_id,
            is_active=True,
        )

        pages = get_validation_pages(context)

        if not pages:

            raise ValueError(
                "No HTML pages found for validation."
            )

        results = []

        for page in pages:

            image_results = check_images(
                directory=snapshots["after_directory"],
                page_path=page,
                live_url=site.live_url,
            )

            for check_type, result in image_results.items():

                result["details"]["commit_sha"] = (
                    context["head_commit_sha"]
                )

                results.append(
                    (page, check_type, result)
                )

        saved_results = []

        with transaction.atomic():

            run = AIRun.objects.select_for_update().filter(
                pk=run_id,
                workspace_id=workspace_id,
                status="checking",
                change_request__workspace_id=workspace_id,
                change_request__status="checking",
                head_commit_sha=context["head_commit_sha"],
            ).first()

            if not run:

                raise GitHubSecurityError(
                    "Validation context changed."
                )

            for page, check_type, result in results:

                record, created = (
                    CheckResult.objects.get_or_create(
                        workspace_id=workspace_id,
                        ai_run=run,
                        page_path=page,
                        check_type=check_type,
                        attempt_number=attempt_number,
                        defaults={
                            "status": result["status"],
                            "details": result["details"],
                        },
                    )
                )

                if not created and (
                    record.status != result["status"]
                    or record.details != result["details"]
                ):

                    raise ValueError(
                        "Validation result changed. "
                        "A new validation attempt is required."
                    )

                saved_results.append(record)

        return saved_results

# ==========================================
# HTML title validation
# ==========================================

def check_page_title(directory, page_path):

    try:

        parser = parse_html_page(
            directory,
            page_path,
        )

    except (OSError, ValueError):

        return {
            "status": "error",
            "details": {
                "page_path": page_path,
                "message": "Unable to read HTML page.",
            },
        }

    issues = []

    titles = parser.titles

    # Check whether the title exists.

    if not titles:

        issues.append({
            "reason": "Missing HTML title element",
        })

    # Check for multiple title elements.

    if len(titles) > 1:

        issues.append({
            "reason": "Multiple HTML title elements",
            "count": len(titles),
        })

    # Check each title.

    for title in titles:

        if not title["text"].strip():

            issues.append({
                "line": title["line"],
                "reason": "Empty HTML title",
            })

        if not title["closed"]:

            issues.append({
                "line": title["line"],
                "reason": "Unclosed HTML title element",
            })

    return {
        "status": (
            "failed" if issues else "passed"
        ),

        "details": {

            "page_path": page_path,

            "message": (
                "HTML title issues detected."
                if issues
                else "HTML title validation passed."
            ),

            "title_count": len(titles),

            "title": (
                titles[0]["text"]
                if titles
                else ""
            ),

            "issue_count": len(issues),

            "issues": issues,

        },
    }
# ==========================================
# Combined HTML page validation
# ==========================================

def check_html_page(
    directory,
    page_path,
    live_url,
    *,
    max_image_size_bytes=None,
    external_checker=None,
):

    results = {}

    # 1. Broken internal links

    results["broken_link"] = check_broken_links(
        directory=directory,
        page_path=page_path,
        live_url=live_url,
        external_checker=external_checker,
    )

    # 2. Missing alt attributes
    # 3. Missing image files

    results.update(
        check_images(
            directory=directory,
            page_path=page_path,
            live_url=live_url,
            max_image_size_bytes=max_image_size_bytes,
        )
    )

    # 4. Missing or invalid HTML title

    results["missing_title"] = check_page_title(
        directory=directory,
        page_path=page_path,
    )

    return results
# ==========================================
# Run and save all HTML validation checks
# ==========================================

def run_html_checks(
    workspace_id,
    run_id,
    attempt_number=1,
):

    if attempt_number < 1:

        raise ValueError(
            "Invalid validation attempt."
        )

    with create_website_snapshots(
        workspace_id=workspace_id,
        run_id=run_id,
    ) as snapshots:

        context = snapshots["context"]

        site = ClientSite.objects.get(
            pk=context["site_id"],
            workspace_id=workspace_id,
            is_active=True,
        )

        pages = get_validation_pages(context)

        if not pages:

            raise ValueError(
                "No HTML pages found for validation."
            )

        results = []
        external_checker = ExternalLinkChecker()
        for page in pages:

            page_results = check_html_page(
                directory=snapshots["after_directory"],
                page_path=page,
                live_url=site.live_url,
                external_checker=external_checker,
            )

            for check_type, result in page_results.items():

                result["details"]["commit_sha"] = (
                    context["head_commit_sha"]
                )

                results.append(
                    (page, check_type, result)
                )

        saved_results = []

        with transaction.atomic():

            run = AIRun.objects.select_for_update().filter(
                pk=run_id,
                workspace_id=workspace_id,
                status="checking",
                change_request__workspace_id=workspace_id,
                change_request__status="checking",
                head_commit_sha=context["head_commit_sha"],
            ).first()

            if not run:

                raise GitHubSecurityError(
                    "Validation context changed."
                )

            for page, check_type, result in results:

                record, created = (
                    CheckResult.objects.get_or_create(
                        workspace_id=workspace_id,
                        ai_run=run,
                        page_path=page,
                        check_type=check_type,
                        attempt_number=attempt_number,
                        defaults={
                            "status": result["status"],
                            "details": result["details"],
                        },
                    )
                )

                if not created and (
                    record.status != result["status"]
                    or record.details != result["details"]
                ):

                    raise ValueError(
                        "Validation result changed. "
                        "A new validation attempt is required."
                    )

                saved_results.append(record)

        return saved_results
