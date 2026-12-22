import XCTest

/// Drives the installed StoryReel app on the simulator:
/// dismisses the iOSGods activation dialog by tapping "Thank you!"
/// (device point201,553 of402x874), then navigates the feed and an
/// episode cell. Screenshots are taken by the CI shell around this test.
class DialogTests: XCTestCase {
    func testDismissAndNavigate() {
        let app = XCUIApplication(bundleIdentifier: "com.storyreel.tv.ios")
        app.launch()
        sleep(6) // activation dialog presents around +3s

        // "Thank you!" button center
        let thankYou = app.coordinate(
            withNormalizedOffset: CGVector(dx: 201.0 / 402.0, dy: 553.0 / 874.0)
        )
        thankYou.tap()
        sleep(3)

        // If the dialog is gone the home feed is visible: tap a feed card.
        let feed = app.coordinate(
            withNormalizedOffset: CGVector(dx: 200.0 / 402.0, dy: 350.0 / 874.0)
        )
        feed.tap()
        sleep(6)

        // Episode cell area of the episodes panel (opens/plays an episode).
        let episode = app.coordinate(
            withNormalizedOffset: CGVector(dx: 213.0 / 402.0, dy: 296.0 / 874.0)
        )
        episode.tap()
        sleep(6)
    }
}
