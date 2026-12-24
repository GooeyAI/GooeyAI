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
  try {
    const { result, credential } = await openSsoPopup(providerId);
    if (result) {
      await handleAuthResult(result);
    } else {
      await signInWithSsoCredential(credential);
    }
  } catch (e) {
    // they closed the popup, or opened another one
    if (
      e.code === "auth/popup-closed-by-user" ||
      e.code === "auth/cancelled-popup-request"
    ) {
      return;
    }
    console.error(e);
    showSsoError(e.message);
  }
}

async function openSsoPopup(providerId) {
  const provider = providerId.startsWith("saml.")
    ? new firebase.auth.SAMLAuthProvider(providerId)
    : new firebase.auth.OAuthProvider(providerId);
  const { currentUser } = firebase.auth();
  try {
    // upgrade the anonymous user to a permanent account
    if (currentUser) {
      return { result: await currentUser.linkWithPopup(provider) };
    }
    return { result: await firebase.auth().signInWithPopup(provider) };
  } catch (e) {
    // they signed in, but this SSO login or its email already has an account
    if (e.credential) return { credential: e.credential };
    throw e;
  }
}

async function signInWithSsoCredential(credential) {
  try {
    await handleCredential(credential);
  } catch (e) {
    if (e.code !== "auth/account-exists-with-different-credential") throw e;
    // firebase refuses SSO if the email has another login, so clear that & retry
    await clearOldLogin(credential);
    await handleCredential(credential);
  }
}

async function clearOldLogin(credential) {
  const response = await fetch("/__/login/sso/clear-old-login/", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(credential.toJSON()),
  });
  if (response.ok) return;
  const { error } = await response.json().catch(() => ({}));
  throw new Error(error || "Something went wrong.");
}

function showSsoError(message) {
  const container = document.getElementById("login-sso");
  container.innerHTML = `
    <div class="alert alert-danger" role="alert"></div>
    <a href="">Try again</a>
  `;
  container.querySelector(".alert").textContent = message;
}
