# The cask for the tap andrjucha7/homebrew-tap (Casks/tokenvoice.rb). scripts/publish.sh fills in
# version and sha256 for each release; copy its output into the tap (docs: packaging/homebrew/README.md).
cask "tokenvoice" do
  version "0.0.0"
  sha256 "0000000000000000000000000000000000000000000000000000000000000000"

  url "https://github.com/andrjucha7/TokenVoice/releases/download/v#{version}/TokenVoice-#{version}.dmg"
  name "TokenVoice"
  desc "Reads AI coding agent replies aloud with on-device voices"
  homepage "https://github.com/andrjucha7/TokenVoice"

  livecheck do
    url "https://github.com/andrjucha7/TokenVoice/releases/latest/download/appcast.xml"
    strategy :sparkle
  end

  auto_updates true
  depends_on arch: :arm64
  depends_on macos: ">= :sonoma"

  app "TokenVoice.app"

  zap trash: [
    "~/Library/Application Support/TokenVoice",
    "~/Library/Caches/io.tokenvoice.TokenVoice",
    "~/Library/HTTPStorages/io.tokenvoice.TokenVoice",
    "~/Library/Preferences/io.tokenvoice.TokenVoice.plist",
  ]
end
