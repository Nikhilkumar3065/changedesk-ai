if __name__ == "__main__":
    from pathlib import Path
    from playwright.sync_api import sync_playwright


    # Screenshot output directory

    BASE_DIR = Path(__file__).resolve().parent

    SCREENSHOT_DIR = BASE_DIR / "screenshots"

    SCREENSHOT_DIR.mkdir(
        parents=True,
        exist_ok=True
    )


    # Sample websites

    WEBSITES = {
        "careplus-clinic": (
            "https://nikhilkumar3065.github.io/careplus-clinic/"
        ),
        "fitzone-gym": (
            "https://nikhilkumar3065.github.io/fitzone-gym/"
        ),
        "spice-garden-restaurant": (
            "https://nikhilkumar3065.github.io/spice-garden-restaurant/"
        )
    }


    passed = 0

    print("Testing Playwright screenshot functionality...")
    print("=" * 50)


    with sync_playwright() as playwright:

        # Launch Chromium

        browser = playwright.chromium.launch(
            headless=True
        )

        print("PASS: Chromium browser launched.")

        # Create browser context

        context = browser.new_context(
            viewport={
                "width": 1440,
                "height": 900
            },
            device_scale_factor=1
        )

        for website_name, website_url in WEBSITES.items():

            print("\n" + "=" * 50)

            print("Website:", website_name)

            print("URL:", website_url)

            page = context.new_page()

            try:

                # Open website

                response = page.goto(
                    website_url,
                    wait_until="load",
                    timeout=30000
                )

                if response is None:

                    raise RuntimeError(
                        "No HTTP response received."
                    )

                if not response.ok:

                    raise RuntimeError(
                        f"Website returned HTTP {response.status}"
                    )

                print("HTTP Status:", response.status)

                print("Page Title:", page.title())

                # Wait for fonts

                page.evaluate("document.fonts.ready")

                # Load lazy images before screenshot

                page.evaluate("""
                async () => {
                    const images = Array.from(
                        document.images
                    );

                    await Promise.race([
                        Promise.all(
                            images.map(async image => {
                                image.loading = "eager";

                                try {
                                    await image.decode();
                                } catch (error) {
                                    // Broken images remain visible
                                    // for website health testing.
                                }
                            })
                        ),
                        new Promise(resolve =>
                            setTimeout(resolve, 10000)
                        )
                    ]);
                }
            """)

                # Screenshot filename

                screenshot_path = (
                    SCREENSHOT_DIR
                    / f"{website_name}-before.png"
                )

                # Capture full website screenshot

                page.screenshot(
                    path=str(screenshot_path),
                    full_page=True,
                    animations="disabled",
                    timeout=30000
                )

                print("Screenshot saved:", screenshot_path.name)

                print(
                    "Screenshot size:",
                    round(
                        screenshot_path.stat().st_size / 1024,
                        2
                    ),
                    "KB"
                )

                print("PASS:", website_name)

                passed += 1

            except Exception as error:

                print("FAILED:", error)

            finally:

                page.close()

        context.close()

        browser.close()


    # Final summary

    print("\n" + "=" * 50)

    print("PLAYWRIGHT TEST SUMMARY")

    print("=" * 50)

    print("Total websites:", len(WEBSITES))

    print("Passed:", passed)

    print("Failed:", len(WEBSITES) - passed)

    if passed == len(WEBSITES):

        print("\nPASS: All website screenshots captured.")

    else:

        print("\nFAILED: Some screenshots could not be captured.")

    print("=" * 50)