document.getElementById("locate")?.addEventListener("click", () => {
  const status = document.getElementById("location-status");
  if (!navigator.geolocation) {
    status.textContent = "Location is unavailable. Enter coordinates manually.";
    return;
  }
  status.textContent = "Finding your location…";
  navigator.geolocation.getCurrentPosition(
    (position) => {
      document.getElementById("id_latitude").value =
        position.coords.latitude.toFixed(6);
      document.getElementById("id_longitude").value =
        position.coords.longitude.toFixed(6);
      status.textContent = "Location added. Review and continue.";
    },
    () => {
      status.textContent =
        "Location permission was unavailable. Enter your coordinates manually.";
    },
    { timeout: 10000 },
  );
});
