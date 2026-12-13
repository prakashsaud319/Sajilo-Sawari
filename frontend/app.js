const $ = (selector) => document.querySelector(selector);
const state = { account: null, me: null, pendingPhone: "", pendingName: "", pickup: null, lang: localStorage.getItem("sajilo-language") || "en", timer: null };
const terminal = new Set(["completed", "cancelled"]);
const labels = {
  en: { book: "Book a ride", trips: "My trips", driver: "Driver", admin: "Admin", signout: "Sign out", name: "Namaste", passenger: "PASSENGER", signIn: "Sign in or create an account", getCode: "Get a development code", codeOnly: "Development code only. No SMS was sent.", continue: "Continue", request: "Request an auto", cash: "Cash ride", approved: "Approved", pending: "Pending review", rejected: "Application needs an update", online: "Online", offline: "Offline", noDrivers: "No approved drivers are online in this city right now.", noTrips: "No trips yet.", emptyApps: "No driver applications yet.", error: "Something went wrong. Please try again." },
  ne: { book: "सवारी बोलाउनुहोस्", trips: "मेरा यात्राहरू", driver: "चालक", admin: "प्रशासन", signout: "साइन आउट", name: "नमस्ते", passenger: "यात्रु", signIn: "साइन इन वा खाता बनाउनुहोस्", getCode: "विकास कोड लिनुहोस्", codeOnly: "विकास कोड मात्र। SMS पठाइएको छैन।", continue: "अगाडि बढ्नुहोस्", request: "अटो अनुरोध गर्नुहोस्", cash: "नगद सवारी", approved: "स्वीकृत", pending: "समीक्षामा", rejected: "आवेदन सच्याउनुपर्छ", online: "अनलाइन", offline: "अफलाइन", noDrivers: "अहिले यस सहरमा कुनै स्वीकृत चालक अनलाइन छैनन्।", noTrips: "अहिलेसम्म कुनै यात्रा छैन।", emptyApps: "अहिलेसम्म चालक आवेदन छैन।", error: "केही समस्या आयो। फेरि प्रयास गर्नुहोस्।" }
};

async function api(path, options = {}) {
  const response = await fetch(`/api/${path}`, { credentials: "same-origin", cache: "no-store", ...options, headers: { "Content-Type": "application/json", ...(options.headers || {}) } });
  if (response.status === 204) return null;
  const value = await response.json().catch(() => ({}));
  if (!response.ok) throw new Error(value.detail || `Request failed (${response.status})`);
  return value;
}
function showAlert(message) { const alert = $("#globalAlert"); alert.textContent = message; alert.classList.remove("hidden"); window.scrollTo({ top: 0, behavior: "smooth" }); }
function clearAlert() { $("#globalAlert").classList.add("hidden"); }
function setButtonBusy(button, busy, text) { if (!button) return; button.disabled = busy; if (busy) { button.dataset.oldText = button.textContent; button.textContent = text || "Please wait…"; } else if (button.dataset.oldText) { button.textContent = button.dataset.oldText; delete button.dataset.oldText; } }
function escapeText(value) { return String(value ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" })[c]); }
function currentCity() { return $("#cityFilter").value; }
function language() { return labels[state.lang] || labels.en; }
function formatStatus(status) { return escapeText(status.replaceAll("_", " ")); }
function fare(distance, type, seats) { const base = type === "solo" ? 40 : 25; const perKm = type === "solo" ? 20 : 12; const minimum = type === "solo" ? 60 : 40; const perSeat = Math.max(minimum, base + Math.floor(Number(distance) * perKm + .5)); return Math.floor((type === "solo" ? perSeat : perSeat * Number(seats)) / 5 + .5) * 5; }

async function init() {
  applyLanguage();
  try { const health = await api("health"); $("#apiStatus").textContent = `API · ${health.status}`; $("#apiStatus").classList.add("good"); }
  catch { $("#apiStatus").textContent = "API unavailable"; $("#apiStatus").classList.add("bad"); }
  try {
    state.me = await api("me"); state.account = state.me;
    $("#authView").classList.add("hidden"); $("#appView").classList.remove("hidden"); $("#logoutButton").classList.remove("hidden");
    configureRole(); await refreshAll();
    if (state.me.role === "passenger") await loadPlaces();
    state.timer = window.setInterval(() => void refreshAll(true), 12000);
  } catch { $("#authView").classList.remove("hidden"); $("#appView").classList.add("hidden"); }
  loadCapabilities();
}
function configureRole() {
  const t = language();
  $("#welcomeTitle").textContent = `${t.name}, ${state.me.name}`;
  $("#roleEyebrow").textContent = state.me.role === "driver" ? (state.lang === "ne" ? "चालक खाता" : "DRIVER ACCOUNT") : state.me.role.toUpperCase() + " ACCOUNT";
  $("#welcomeHint").textContent = state.me.role === "admin" ? "Review driver applications and manage access." : state.me.role === "driver" ? "Availability and trip offers are connected to your approved driver profile." : "Your bookings and current driver availability are shown from the live service.";
  $("#adminTab").classList.toggle("hidden", state.me.role !== "admin");
  $("[data-tab=book]").classList.toggle("hidden", state.me.role !== "passenger");
  $("[data-tab=driver]").classList.toggle("hidden", state.me.role === "admin");
  const allowed = state.me.role === "admin" ? ["admin", "trips"] : state.me.role === "driver" ? ["driver", "trips"] : ["book", "trips"];
  const active = document.querySelector(".tab.active")?.dataset.tab;
  if (!allowed.includes(active)) activateTab(state.me.role === "admin" ? "admin" : state.me.role === "driver" ? "driver" : "book");
  $("#rideForm").classList.toggle("hidden", state.me.role !== "passenger");
}
function activateTab(tab) {
  const allowed = state.me?.role === "admin" ? ["admin", "trips"] : state.me?.role === "driver" ? ["driver", "trips"] : ["book", "trips"];
  if (!allowed.includes(tab)) return;
  document.querySelectorAll(".tab").forEach((button) => button.classList.toggle("active", button.dataset.tab === tab));
  for (const name of ["book", "trips", "driver", "admin"]) $(`#${name}Panel`).classList.toggle("hidden", name !== tab);
  if (tab === "trips") void loadTrips();
  if (tab === "driver") void renderDriver();
  if (tab === "admin") void loadApplications();
}
async function refreshAll(quiet = false) {
  try { state.me = await api("me"); configureRole(); await loadDrivers(); if (state.me.role === "passenger") await loadPlaces(); if (!quiet && !$("#tripsPanel").classList.contains("hidden")) await loadTrips(); if (state.me.role === "admin" && !$("#adminPanel").classList.contains("hidden")) await loadApplications(); if (state.me.role === "driver" && !$("#driverPanel").classList.contains("hidden")) await renderDriver(); }
  catch (error) { if (!quiet) showAlert(error.message); }
}
async function loadCapabilities() {
  try { const c = await api("capabilities"); const sms = c.sms === "development_code_only" ? "Development code only · no SMS" : "SMS unavailable"; $("#capabilities").textContent = `${sms} · cash only`; }
  catch { $("#capabilities").textContent = "API capability status unavailable"; }
}
async function loadDrivers() {
  if (state.me?.role !== "passenger") return;
  try {
    const drivers = await api(`drivers?city=${encodeURIComponent(currentCity())}`);
    $("#driversList").innerHTML = drivers.length ? drivers.map((d) => `<div class="driver-item"><div><strong>${escapeText(d.name)}</strong><small>${escapeText(d.city)} · ${d.vehicle_type === "electric_auto" ? "Electric auto" : "Auto rickshaw"}</small></div><span class="status-chip online">Online</span></div>`).join("") : `<p class="empty">${language().noDrivers}</p>`;
  } catch (error) { $("#driversList").innerHTML = `<p class="error-inline">${escapeText(error.message)}</p>`; }
}
function tripCodeFor(id) { try { return sessionStorage.getItem(`sajilo-code-${id}`) || ""; } catch { return ""; } }
function renderRide(ride) {
  const code = tripCodeFor(ride.id);
  const isDriver = state.me.role === "driver";
  const actions = [];
  if (isDriver && ride.status === "requested") actions.push(`<button class="primary" data-ride-action="accept" data-id="${ride.id}">Accept trip</button>`);
  if (isDriver && ride.status === "accepted") actions.push(`<button class="secondary" data-ride-action="arrive" data-id="${ride.id}">Mark arrived</button>`);
  if (isDriver && ride.status === "arrived") actions.push(`<label class="code-entry">Passenger trip code<input data-trip-code="${ride.id}" inputmode="numeric" maxlength="4" pattern="[0-9]{4}" placeholder="4 digits" /></label><button class="primary" data-ride-action="start" data-id="${ride.id}">Start ride</button>`);
  if (isDriver && ride.status === "started") actions.push(`<button class="primary" data-ride-action="complete" data-id="${ride.id}">Complete ride</button>`);
  if (["requested", "accepted", "arrived"].includes(ride.status) && (state.me.role !== "driver" || ride.driver_name)) actions.push(`<button class="secondary" data-ride-action="cancel" data-id="${ride.id}">Cancel</button>`);
  const chat = ride.status !== "requested" ? `<details class="chat-box" data-chat="${ride.id}"><summary>Trip messages</summary><div class="message-list" data-messages="${ride.id}"><p class="empty">Open to load messages.</p></div>${["accepted", "arrived", "started"].includes(ride.status) ? `<form class="chat-form" data-chat-form="${ride.id}"><input name="body" maxlength="1000" placeholder="Message your trip partner" required /><button class="secondary" type="submit">Send</button></form>` : ""}</details>` : "";
  const rating = !isDriver && ride.status === "completed" && ride.driver_name ? ride.rating_stars ? `<p>Thanks for rating this trip: ${ride.rating_stars}/5</p>` : `<form class="rating-form" data-rating-form="${ride.id}"><label>Rate your ride<select name="stars"><option value="5">5 · Great</option><option value="4">4 · Good</option><option value="3">3 · Okay</option><option value="2">2 · Poor</option><option value="1">1 · Very poor</option></select></label><label>Comment (optional)<input name="comment" maxlength="500" /></label><button class="secondary" type="submit">Send rating</button></form>` : "";
  return `<article class="ride-card"><div class="ride-head"><div><span class="status-chip ${escapeText(ride.status)}">${formatStatus(ride.status)}</span><small>${escapeText(ride.city)} · ${new Date(ride.created_at).toLocaleString()}</small></div><strong>Rs ${Number(ride.fare_npr).toLocaleString("en-IN")}</strong></div><h3>${escapeText(ride.pickup)} → ${escapeText(ride.destination)}</h3><p>${escapeText(ride.distance_km)} km · ${escapeText(ride.ride_type)} · ${ride.seats} seat(s) · cash</p>${isDriver ? `<p>Passenger: ${escapeText(ride.passenger_name)}${ride.driver_name ? ` · Driver: ${escapeText(ride.driver_name)}` : ""}</p>` : `<p>${ride.driver_name ? `Driver: ${escapeText(ride.driver_name)}` : "Waiting for a driver to accept"}</p>`}${ride.pin_shared ? `<p>Pickup pin shared${ride.pickup_pin ? ` · ${Number(ride.pickup_pin.latitude).toFixed(4)}, ${Number(ride.pickup_pin.longitude).toFixed(4)}` : " · visible to assigned driver"}</p>` : ""}${code && !isDriver && !terminal.has(ride.status) ? `<p>Trip code: <span class="ride-code">${escapeText(code)}</span></p>` : ""}${ride.cancellation_reason ? `<p>Reason: ${escapeText(ride.cancellation_reason)}</p>` : ""}${actions.length ? `<div class="ride-actions">${actions.join("")}</div>` : ""}${chat}${rating}</article>`;
}
async function loadTrips() {
  const list = $("#tripsList"); list.innerHTML = "<p class='empty'>Refreshing current trips…</p>";
  try { const rides = await api("rides"); list.innerHTML = rides.length ? rides.map(renderRide).join("") : `<p class="empty">${language().noTrips}</p>`; }
  catch (error) { list.innerHTML = `<p class="error-inline">${escapeText(error.message)}</p>`; }
}
async function renderDriver() {
  const container = $("#driverContent");
  try { state.me = await api("me"); } catch (error) { container.textContent = error.message; return; }
  const profile = state.me.driver;
  if (!profile) {
    container.innerHTML = `<div class="section-title"><div><p class="eyebrow">DRIVER MODE</p><h2>Apply to drive</h2></div></div><p class="subtle">Applications are reviewed by the local administrator. You cannot appear to passengers or accept trips before approval.</p><form id="driverApplyForm"><div class="form-row"><label>City<select name="city"><option>Mahendranagar</option><option>Dhangadhi</option></select></label><label>Vehicle<select name="vehicle_type"><option value="auto">Auto rickshaw</option><option value="electric_auto">Electric auto</option></select></label></div><label>Plate number<input name="plate" required minlength="2" maxlength="20" /></label><button class="primary" type="submit">Submit driver application</button></form>`;
    $("#driverApplyForm").addEventListener("submit", async (event) => { event.preventDefault(); const f = new FormData(event.currentTarget); try { await api("drivers/apply", { method: "POST", body: JSON.stringify({ city: f.get("city"), vehicle_type: f.get("vehicle_type"), plate_number: f.get("plate") }) }); await refreshAll(); } catch (error) { showAlert(error.message); } });
    return;
  }
  if (profile.status !== "approved") {
    const label = profile.status === "pending" ? language().pending : language().rejected;
    container.innerHTML = `<p class="eyebrow">DRIVER APPLICATION</p><h2>${escapeText(label)}</h2><p class="subtle">Your application is saved. Availability is disabled until an administrator records an approval.</p><span class="status-chip ${escapeText(profile.status)}">${escapeText(profile.status)}</span>`;
    return;
  }
  container.innerHTML = `<div class="section-title"><div><p class="eyebrow">APPROVED DRIVER</p><h2>Your driver workspace</h2><p class="subtle">${escapeText(profile.vehicle_type)} · ${profile.online ? language().online : language().offline}</p></div><span class="status-chip approved">Approved</span></div><p class="notice">Going online publishes your name and vehicle type to passengers in your selected city. Precise location is not shared unless you use a ride's opt-in pickup pin.</p><div class="driver-controls"><label>Operating city<select id="driverCity" disabled><option>${escapeText(profile.city || "Mahendranagar")}</option></select></label><button id="availabilityButton" class="${profile.online ? "secondary" : "primary"}" type="button">${profile.online ? "Go offline" : "Go online"}</button></div><div class="separator"></div><h3>Trip offers</h3><p class="subtle">Refreshes from the server every 12 seconds. Accept only rides you can serve.</p><div id="driverTrips" class="list-state">Loading trips…</div>`;
  $("#availabilityButton").addEventListener("click", async () => { try { await api("driver/availability", { method: "PUT", body: JSON.stringify({ online: !profile.online }) }); await refreshAll(); } catch (error) { showAlert(error.message); } });
  try { const [rides, summary] = await Promise.all([api("rides"), api("driver/summary")]); $("#driverTrips").innerHTML = `<p class="notice">${summary.completed_rides} completed rides · Rs ${summary.cash_fares_recorded_npr.toLocaleString("en-IN")} recorded fares · ${summary.average_rating ? `${summary.average_rating}/5 average rating` : "no ratings yet"}. ${escapeText(summary.payment_note)}</p>` + (rides.length ? rides.map(renderRide).join("") : `<p class="empty">${language().noTrips}</p>`); } catch (error) { $("#driverTrips").textContent = error.message; }
}
async function loadApplications() {
  try { const items = await api("admin/drivers"); $("#adminList").innerHTML = items.length ? items.map((item) => `<article class="application-card"><div class="ride-head"><div><strong>${escapeText(item.name)} · ${escapeText(item.city)}</strong><small>${escapeText(item.vehicle_type)} · Plate ${escapeText(item.plate_number)}</small></div><span class="status-chip ${escapeText(item.status)}">${escapeText(item.status)}</span></div>${item.status === "pending" ? `<div class="ride-actions"><button class="primary" data-driver-decision="approved" data-id="${item.id}">Approve</button><button class="secondary" data-driver-decision="rejected" data-id="${item.id}">Request changes</button></div>` : ""}</article>`).join("") : `<p class="empty">${language().emptyApps}</p>`; }
  catch (error) { $("#adminList").innerHTML = `<p class="error-inline">${escapeText(error.message)}</p>`; }
}
async function loadPlaces() {
  try { const places = await api("places"); $("#savedPlacesList").innerHTML = places.length ? places.map((place) => `<div class="saved-place"><button type="button" class="saved-place-fill" data-place="${place.id}">${escapeText(place.label)} · ${escapeText(place.landmark)} (${escapeText(place.city)})</button><button type="button" class="saved-place-delete" data-delete-place="${place.id}" aria-label="Delete ${escapeText(place.label)}">×</button></div>`).join("") : `<p class="empty">No saved places on this account.</p>`; }
  catch (error) { $("#savedPlacesList").textContent = error.message; }
}
async function loadMessages(rideId) {
  const area = document.querySelector(`[data-messages="${rideId}"]`); if (!area) return;
  try { const messages = await api(`rides/${rideId}/messages`); area.innerHTML = messages.length ? messages.map((message) => `<p class="message"><strong>${escapeText(message.sender_name)}</strong><span>${escapeText(message.body)}</span><small>${new Date(message.created_at).toLocaleTimeString()}</small></p>`).join("") : `<p class="empty">No messages in this trip.</p>`; }
  catch (error) { area.textContent = error.message; }
}
async function handleRideAction(button) {
  const id = button.dataset.id; const action = button.dataset.rideAction;
  try {
    let body;
    if (action === "start") { const input = document.querySelector(`[data-trip-code="${id}"]`); body = { code: input?.value || "" }; }
    if (action === "cancel") body = { reason: "Cancelled by participant" };
    await api(`rides/${id}/${action}`, { method: "POST", body: body ? JSON.stringify(body) : undefined });
    await loadTrips(); if (state.me.role === "driver") await renderDriver();
  } catch (error) { showAlert(error.message); }
}
function applyLanguage() {
  document.documentElement.lang = state.lang === "ne" ? "ne" : "en";
  $("#languageButton").textContent = state.lang === "ne" ? "English" : "नेपाली";
  const t = language();
  document.querySelectorAll("[data-tab]").forEach((button) => { button.textContent = t[button.dataset.tab] || button.dataset.tab; });
  $("#logoutButton").textContent = t.signout;
  $("#authForm h2").textContent = t.signIn;
  $("#authForm button[type=submit]").textContent = t.getCode;
  $("#otpNotice").textContent = t.codeOnly;
  $("#verifyButton").textContent = t.continue;
  if (state.me) configureRole();
}

$("#authForm").addEventListener("submit", async (event) => {
  event.preventDefault(); clearAlert();
  const button = event.currentTarget.querySelector("button[type=submit]"); setButtonBusy(button, true, "Creating code…");
  const form = new FormData(event.currentTarget); state.pendingPhone = String(form.get("phone")); state.pendingName = String(form.get("name"));
  try { const result = await api("auth/request-otp", { method: "POST", body: JSON.stringify({ phone: state.pendingPhone }) }); $("#authRequestStep").classList.add("hidden"); $("#authVerifyStep").classList.remove("hidden"); $("#authForm [name=code]").value = result.development_code || ""; $("#otpNotice").textContent = `${language().codeOnly} ${result.development_code ? `Code: ${result.development_code}` : ""}`; }
  catch (error) { showAlert(error.message); } finally { setButtonBusy(button, false); }
});
$("#verifyButton").addEventListener("click", async () => {
  clearAlert(); const button = $("#verifyButton"); setButtonBusy(button, true, "Signing in…");
  const code = $("#authForm [name=code]").value;
  try { await api("auth/verify-otp", { method: "POST", body: JSON.stringify({ phone: state.pendingPhone, code, name: state.pendingName, language: state.lang }) }); await init(); }
  catch (error) { showAlert(error.message); } finally { setButtonBusy(button, false); }
});
$("#changePhoneButton").addEventListener("click", () => { $("#authRequestStep").classList.remove("hidden"); $("#authVerifyStep").classList.add("hidden"); });
$("#logoutButton").addEventListener("click", async () => { await api("auth/logout", { method: "POST" }); state.me = state.account = null; if (state.timer) clearInterval(state.timer); location.reload(); });
$("#languageButton").addEventListener("click", () => { state.lang = state.lang === "en" ? "ne" : "en"; localStorage.setItem("sajilo-language", state.lang); applyLanguage(); });
document.querySelectorAll("[data-tab]").forEach((button) => button.addEventListener("click", () => activateTab(button.dataset.tab)));
$("#cityFilter").addEventListener("change", () => { void loadDrivers(); });
$("#refreshButton").addEventListener("click", () => void loadDrivers());
$("#tripsRefresh").addEventListener("click", () => void loadTrips());
$("#adminRefresh").addEventListener("click", () => void loadApplications());
$("#savePickup").addEventListener("click", async () => {
  const landmark = $("#rideForm [name=pickup]").value.trim(); const label = $("#placeLabel").value.trim();
  if (landmark.length < 2 || label.length < 1) { showAlert("Enter a pickup landmark and a short saved-place name first."); return; }
  try { await api("places", { method: "POST", body: JSON.stringify({ label, landmark, city: currentCity() }) }); $("#placeLabel").value = ""; await loadPlaces(); }
  catch (error) { showAlert(error.message); }
});
document.querySelectorAll("#rideForm [name=distance], #rideForm [name=rideType], #rideForm [name=seats]").forEach((input) => input.addEventListener("input", () => { const type = $("#rideForm [name=rideType]").value; $("#seatsField").classList.toggle("hidden", type !== "shared"); $("#farePreview").textContent = `Rs ${fare($("#rideForm [name=distance]").value, type, $("#rideForm [name=seats]").value).toLocaleString("en-IN")}`; }));
$("#locationButton").addEventListener("click", () => {
  const status = $("#locationStatus");
  if (!navigator.geolocation) { status.textContent = "This browser does not provide location access."; return; }
  status.textContent = "Waiting for your permission…";
  navigator.geolocation.getCurrentPosition((position) => { state.pickup = { latitude: position.coords.latitude, longitude: position.coords.longitude }; $("#rideForm [name=sharePin]").checked = true; status.textContent = "Location captured locally. It will be sent only if you confirm this booking with the share option on."; }, (error) => { status.textContent = error.code === 1 ? "Location permission was denied. You can still enter a landmark." : "Location is unavailable. You can still enter a landmark."; }, { enableHighAccuracy: false, timeout: 12000, maximumAge: 60000 });
});
$("#rideForm").addEventListener("submit", async (event) => {
  event.preventDefault(); clearAlert(); const form = new FormData(event.currentTarget); const type = String(form.get("rideType"));
  const payload = { city: currentCity(), pickup: form.get("pickup"), destination: form.get("destination"), distance_km: Number(form.get("distance")), ride_type: type, seats: type === "solo" ? 1 : Number(form.get("seats")), payment_method: "cash", share_pin: Boolean(form.get("sharePin")) && Boolean(state.pickup), pickup_latitude: state.pickup?.latitude ?? null, pickup_longitude: state.pickup?.longitude ?? null };
  const submit = event.currentTarget.querySelector("button[type=submit]"); setButtonBusy(submit, true, "Sending request…");
  try { const result = await api("rides", { method: "POST", body: JSON.stringify(payload) }); try { sessionStorage.setItem(`sajilo-code-${result.ride.id}`, result.trip_code); } catch {} $("#tripCode").textContent = result.trip_code; $("#codeDialog").showModal(); event.currentTarget.reset(); state.pickup = null; $("#farePreview").textContent = "Rs 80"; await loadDrivers(); }
  catch (error) { showAlert(error.message); } finally { setButtonBusy(submit, false); }
});
$("#codeDone").addEventListener("click", () => { $("#codeDialog").close(); activateTab("trips"); });
document.addEventListener("click", async (event) => {
  const rideButton = event.target.closest("[data-ride-action]");
  if (rideButton) return void handleRideAction(rideButton);
  const decisionButton = event.target.closest("[data-driver-decision]");
  if (decisionButton) { try { await api(`admin/drivers/${decisionButton.dataset.id}`, { method: "PATCH", body: JSON.stringify({ status: decisionButton.dataset.driverDecision }) }); await loadApplications(); } catch (error) { showAlert(error.message); } }
  const placeButton = event.target.closest("[data-place]");
  if (placeButton) { try { const places = await api("places"); const place = places.find((item) => item.id === placeButton.dataset.place); if (place) { $("#cityFilter").value = place.city; $("#rideForm [name=pickup]").value = place.landmark; await loadDrivers(); } } catch (error) { showAlert(error.message); } }
  const deletePlace = event.target.closest("[data-delete-place]");
  if (deletePlace) { try { await api(`places/${deletePlace.dataset.deletePlace}`, { method: "DELETE" }); await loadPlaces(); } catch (error) { showAlert(error.message); } }
});
document.addEventListener("toggle", (event) => { const details = event.target; if (details.matches?.("details[data-chat]") && details.open) void loadMessages(details.dataset.chat); }, true);
document.addEventListener("submit", async (event) => {
  const chatForm = event.target.closest("[data-chat-form]");
  if (chatForm) { event.preventDefault(); const rideId = chatForm.dataset.chatForm; const field = chatForm.elements.body; try { await api(`rides/${rideId}/messages`, { method: "POST", body: JSON.stringify({ body: field.value }) }); field.value = ""; await loadMessages(rideId); } catch (error) { showAlert(error.message); } }
  const ratingForm = event.target.closest("[data-rating-form]");
  if (ratingForm) { event.preventDefault(); const fields = new FormData(ratingForm); try { await api(`rides/${ratingForm.dataset.ratingForm}/rating`, { method: "POST", body: JSON.stringify({ stars: Number(fields.get("stars")), comment: fields.get("comment") }) }); await loadTrips(); } catch (error) { showAlert(error.message); } }
});
init();
