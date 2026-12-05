const byId = (id) => document.getElementById(id);
const dialog = byId("auth-dialog");
const form = byId("auth-form");
const fields = byId("auth-fields");
const modeButton = byId("auth-mode");
const password = byId("auth-password");
const signIn = byId("sign-in-button");
const signOut = byId("sign-out-button");
let creatingAccount = false;

function message(id, text) {
  const target = byId(id);
  target.textContent = text;
  target.hidden = !text;
}

async function authRequest(action, options = {}) {
  const response = await fetch(`/auth/${action}`, { signal: AbortSignal.timeout(6000), ...options });
  if (!response.ok) {
    const error = await response.json().catch(() => null);
    throw new Error(typeof error?.detail === "string" ? error.detail : "The account service is unavailable.");
  }
  return response.status === 204 ? null : response.json();
}

async function loadAccount() {
  try {
    const account = await authRequest("me", { cache: "no-store" });
    signIn.hidden = Boolean(account);
    signOut.hidden = !account;
    message("account-email", account?.email ?? "");
    byId("profile-title").textContent = account ? "Your profile" : "Guest profile";
    byId("guest-note").hidden = Boolean(account);
    return account;
  } catch {
    message("account-error", "Could not check sign-in status.");
    return null;
  }
}

function showMode(registering) {
  creatingAccount = registering;
  const action = registering ? "Create account" : "Sign in";
  byId("auth-title").textContent = action;
  byId("auth-submit").textContent = action;
  modeButton.textContent = registering ? "Use an existing account" : "Create an account";
  password.minLength = registering ? 15 : 1;
  password.autocomplete = registering ? "new-password" : "current-password";
  byId("password-hint").hidden = !registering;
  password.value = "";
  message("auth-error", "");
}

signIn.addEventListener("click", () => {
  showMode(false);
  dialog.showModal();
});
byId("close-auth").addEventListener("click", () => dialog.close());
dialog.addEventListener("close", () => { password.value = ""; });
modeButton.addEventListener("click", () => showMode(!creatingAccount));

form.addEventListener("submit", async (event) => {
  event.preventDefault();
  message("auth-error", "");
  fields.disabled = true;
  modeButton.disabled = true;
  try {
    await authRequest(creatingAccount ? "register" : "login", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ email: byId("auth-email").value, password: password.value }),
    });
    window.location.reload();
  } catch (error) {
    message("auth-error", error.message);
    fields.disabled = false;
    modeButton.disabled = false;
  }
});

signOut.addEventListener("click", async () => {
  signOut.disabled = true;
  message("account-error", "");
  try {
    await authRequest("logout", { method: "POST" });
    window.location.reload();
  } catch {
    message("account-error", "Could not sign out. Try again.");
    signOut.disabled = false;
  }
});

export const accountReady = loadAccount();
