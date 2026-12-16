# App-claude (Flutter client app): motion review screenshots

Branch `feat/motion-patterns` (after) vs default branch `claude/insurance-mobile-app-yzzj6c` (before).
Phone 390x844 logical at 2x (780x1688 px), app's real fonts (Inter, Roboto, Material Icons), light theme.
All data is synthetic, served through Riverpod provider overrides in a throwaway capture harness (not in the repo):
"Asha Rao", "Ravi Rao", "Meera Rao", "Demo Industries Pvt Ltd", "Demo Health Insurance Co", DEMO-* IDs.
Every screen below used stubbed data. Screens are hosted directly (no app bar back button on some), so the
top bar can differ slightly from the live app.

Where before and after look identical, the change is motion only and shows in the frame strip for that pattern.

| File | What it shows |
|---|---|
| 01-notification-settings-before.png / -after.png | Settings > Notifications switches at rest (identical at rest; squash shows in 13) |
| 02-privacy-settings-before.png / -after.png | Privacy & data with the AI-features consent switch at rest (identical at rest) |
| 03-delete-account-dialog-before.png / -after.png | Delete-account dialog: before a plain text button; after a hold-to-confirm button with a "Press and hold" hint |
| 04-support-before.png / -after.png | Help & support contact form with Send, at rest (identical at rest; progress shows in 15) |
| 05-portfolio-before.png / -after.png | My insurance filter chips: before Material filter chips with a tick; after one gliding pill |
| 06-policy-detail-before.png / -after.png | Policy detail at rest (identical) |
| 07-policy-menu-open-before.png / -after.png | Policy overflow menu open: before the stock popup over the button; after the menu grown from the button, below it |
| 08-delete-policy-dialog-before.png / -after.png | Delete-policy dialog: before text buttons; after hold-to-confirm |
| 09-clauses-before.png / -after.png | Policy clauses filter chips: before tick chips; after the gliding pill |
| 10-gmc-fetch-cover-before.png / -after.png | Fetch your company cover form, ready to submit (identical at rest) |
| 11-gmc-fetch-submitting-before.png / -after.png | The same form 0.45 s after "Find my cover": before a grey button with a spinner; after the button itself is the progress bar |
| 12-gmc-ecards-before.png / -after.png | Health e-cards at rest (identical at rest; the 3D turn shows in 21 and 23) |
| 13-toggle-squash-frames.png | Toggle squash: the knob stretches while it slides, then lands round (6 frames) |
| 14-hold-to-confirm-frames.png | Hold to confirm on Delete account: the fill grows over 0.9 s of holding, then drains back on early release |
| 15-button-progress-frames.png | Button to progress on Send: left column from the tap frame (the speckle on frame 3 is Android's own tap ripple), the band sweeping; right column the band filling the button when the send ends and the label returning |
| 16-tab-pill-glide-frames.png | Tab pill glide on the portfolio chips: the leading edge moves first, the trailing edge catches up |
| 17-skeleton-handoff-frames.png | Skeleton handoff on the portfolio list's first load: the shimmer sweep reveals the cards, no hard swap |
| 18-origin-menu-frames.png | Origin-aware menu: grows from the overflow button |
| 19-page-transition-frames-before.png | Before: opening a policy from the portfolio, no page transition at all (an instant cut) |
| 19-page-transition-frames-after.png | After: the same push with the calm transition (fade plus a 10 px drift, 240 ms) |
| 20-page-back-frames-before.png / -after.png | Going back: before an instant cut; after the reverse drift (200 ms) |
| 21-ecard-load-frames-before.png | Before: e-cards appear with the skeleton sweep only |
| 21-ecard-3d-turn-frames-after.png | After: each e-card turns over in 3D once (back face with the CapitUp mark, then the front), staggered 90 ms |
| 22-ecard-hover-tilt-frames.png | Mouse only (web/desktop): the e-card at rest, pointer near top-right, pointer near bottom-left (lean of up to about 4 degrees) |
| 23-ecard-3d-turn.gif | The e-card turn in motion (about 2 s, 360 px wide) |
| 24-page-transition.gif | Portfolio to policy detail and back, in motion (about 2.7 s, 360 px wide) |
