initFirebaseUi("#firebaseui-auth-sso-container", [
  {
    provider: "saml.remitly",
    providerName: "Remitly",
    buttonColor: "#212e62",
    iconUrl: "https://storage.googleapis.com/dara-c1b52.appspot.com/daras_ai/media/804efa38-faa2-11f0-8dbd-02420a00015d/Remitly%20Dark%20Symbol%20SVG.png",
  },
  {
    provider: "oidc.rca",
    providerName: "Royal College of Art",
    fullLabel: "Sign in with\nRoyal College of Art",
    buttonColor: "#022b87",
    iconUrl:
      "https://storage.googleapis.com/dara-c1b52.appspot.com/daras_ai/media/f9ec46a4-f199-11f1-b71d-02420a0001ea/RCA.jpg",
  },
]);