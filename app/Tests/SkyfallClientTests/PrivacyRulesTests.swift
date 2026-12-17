import Foundation
import Testing
@testable import SkyfallClient

@Suite struct PrivacyRulesTests {
    @Test func pinnedAndInvalid() {
        let rules = PrivacyRules(["SKYFALL_REDACT_RECTS": "-30,5,100,20"])
        #expect(rules?.pins == [CGRect(x: -30, y: 5, width: 100, height: 20)])
        #expect(PrivacyRules(["SKYFALL_REDACT_RECTS": "0,0,-2,1"]) == nil)
        #expect(PrivacyRules.sensitive("Bearer example"))
        #expect(PrivacyRules.sensitive("1234 5678 9012 3456"))
        #expect(!PrivacyRules.sensitive("normal text"))
    }
}
