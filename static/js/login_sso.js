(async () => {
  await window.waitUntilHydrated;
  // load it before the click: browsers block popups that open after a wait
  await loadAnonymousUser();
  for (const button of document.querySelectorAll("[data-sso-provider]")) {
    button.onclick = () => signInWithSso(button.dataset.ssoProvider);
    button.disabled = false;
  }
})();

async function signInWithSso(providerId) {
  const provider = providerId.startsWith("saml.")
    ? new firebase.auth.SAMLAuthProvider(providerId)
    : new firebase.auth.OAuthProvider(providerId);
  const { currentUser } = firebase.auth();
  let result;
  try {
    if (currentUser) {
      // upgrade the anonymous user to a permanent account
      result = await currentUser.linkWithPopup(provider);
    } else {
      result = await firebase.auth().signInWithPopup(provider);
    }
  } catch (e) {
    // they signed in, but their email or SSO login already has an account:
    // the server takes it from here
    if (e.credential) {
      submitSsoLogin("pendingToken", e.credential.toJSON().pendingToken);
    } else {
      showSsoError(e);
    }
    return;
  }
  submitSsoLogin("idToken", await result.user.getIdToken());
}

function submitSsoLogin(name, value) {
  showLoginProgress();
  const form = document.body.appendChild(document.createElement("form"));
  const input = form.appendChild(document.createElement("input"));
  form.method = "POST";
  form.action = "/login/sso/" + window.location.search;
  input.type = "hidden";
  input.name = name;
  input.value = value;
  form.submit();
}

function showSsoError(e) {
  // they closed the popup, or opened another one
  if (
    e.code === "auth/popup-closed-by-user" ||
    e.code === "auth/cancelled-popup-request"
  ) {
    return;
  }
  console.error(e);
  const alert = document.getElementById("login-sso-error");
  alert.textContent = e.message;
  alert.hidden = false;
}
