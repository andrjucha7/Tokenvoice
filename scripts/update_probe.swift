// Asks the real Sparkle whether an app bundle is offered an update from its SUFeedURL, without
// showing anything or installing (S14). Built and run by `scripts/sparkle.py --probe` and the tests.
//
//   update_probe <TokenVoice.app>
//   prints "offers <version>" and exits 0, or prints why not and exits 1 (none) / 2 (error)
import Foundation
import Sparkle

final class Probe: NSObject, SPUUpdaterDelegate {
    func updater(_ updater: SPUUpdater, didFindValidUpdate item: SUAppcastItem) {
        print("offers \(item.displayVersionString)")
        exit(0)
    }

    func updaterDidNotFindUpdate(_ updater: SPUUpdater, error: Error) {
        print("no update: \(error.localizedDescription)")
        exit(1)
    }

    func updater(_ updater: SPUUpdater, didAbortWithError error: Error) {
        print("error: \(error.localizedDescription)")
        exit(2)
    }
}

let args = CommandLine.arguments
guard args.count == 2, let bundle = Bundle(path: args[1]) else {
    print("usage: update_probe <app bundle>")
    exit(64)
}
let probe = Probe()
let updater = SPUUpdater(hostBundle: bundle, applicationBundle: bundle,
                         userDriver: SPUStandardUserDriver(hostBundle: bundle, delegate: nil), delegate: probe)
do { try updater.start() } catch {
    print("error: \(error.localizedDescription)")
    exit(2)
}
updater.checkForUpdateInformation()
DispatchQueue.main.asyncAfter(deadline: .now() + 30) {
    print("error: no answer within 30 s")
    exit(2)
}
RunLoop.main.run()
