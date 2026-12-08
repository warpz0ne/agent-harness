# Apps and screens

Practices from a consuming mobile and web app (2026-12-08), for any project that ships screens. The short form is in `AGENTS.base.md` under "Apps and screens".

## Sign-in buttons use the provider's own design

- Use each identity provider's own styled button: Apple's `AppleAuthenticationButton` (or the platform's native Sign in with Apple button), and Google's button with the four-colour "G" mark and the words "Sign in with Google". The same goes for any other provider that publishes branding rules.
- Pick the provider's light or dark variant from the app's current theme. Never restyle these buttons in the app's own brand colours, fonts or shapes. Providers' review guidelines require their own styling, and users trust the familiar button.

## Native capabilities sit behind a switch

A native capability that needs a paid developer account, a special entitlement or a review step (for example Sign in with Apple, push notifications, associated domains) goes behind an app-config switch.

- One switch in the app config (for example `ios.usesAppleSignIn` in an Expo `app.json`) decides both whether the UI shows the feature and whether the build carries the entitlement.
- A config plugin removes the entitlement when the switch is off. Installing a library can add an entitlement to every build on its own, and a build signed by a free or personal team then fails to sign. With the switch off, that build still signs and runs.

```js
// plugins/withAppleSignInSwitch.js: keep the entitlement only when the switch is on.
const { withEntitlementsPlist } = require("expo/config-plugins");
module.exports = (config) =>
  withEntitlementsPlist(config, (cfg) => {
    if (cfg.ios?.usesAppleSignIn !== true) delete cfg.modResults["com.apple.developer.applesignin"];
    return cfg;
  });
```

## Room around the notch

- List and form screens get extra room beyond the safe-area inset on any side that has an inset (a notch or a camera island in landscape), so text and controls do not sit right against the cut-out. One shared helper computes the padding for every such screen. In the source app it adds about three spacing units on a side with an inset once the window is 800 points or more across, and never pads less than the plain screen margin.
- The game table, video, maps and other full-bleed screens keep their own layout and handle the insets themselves.

## One control per action

Every action has exactly one control on a screen. When an action is in a menu, do not also show a standalone button for it. In the source app, Pause was both a menu item and a separate button, and the separate button was removed.

## Screens that do not fill the window

On a large window (a tablet, a desktop browser), anchor the header at the top, put the content directly below it, and leave the spare room at the bottom. Do not centre the whole form vertically in the window, which leaves a gap above and makes the screen look broken.

## Check UI changes visually before pushing

- Before any push that changes the UI, take screenshots locally at a phone size, the smallest supported size and a desktop size.
- Look at every screenshot in every theme, including the light theme, before reporting the change as done. A passing test suite does not show a clipped label, a dark-on-dark button or a missing inset.
- This runs locally, so a broken layout never costs a CI run ([ci-and-merge.md](ci-and-merge.md)).
