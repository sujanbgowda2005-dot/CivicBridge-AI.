
(function () {
    "use strict";

    // ==========================================
    // MAP TILE CONFIGURATION
    // ==========================================

    const TILE_URL =
        "https://basemaps.cartocdn.com/light_all/{z}/{x}/{y}{r}.png";

    const TILE_OPTIONS = {
        attribution:
            '&copy; <a href="https://www.openstreetmap.org/copyright">OpenStreetMap</a> contributors &copy; <a href="https://carto.com/attributions">CARTO</a>',
        subdomains: "abcd",
        maxZoom: 19
    };

    function addMapTiles(map) {
        L.tileLayer(TILE_URL, TILE_OPTIONS).addTo(map);
    }

    // ==========================================
    // CITIZEN COMPLAINT LOCATION MAP
    // ==========================================

    const mapElement = document.getElementById("map");

    if (mapElement && window.L) {
        const latInput = document.getElementById("lat");
        const lngInput = document.getElementById("lng");
        const coordsElement = document.getElementById("coords");

        let lat = parseFloat(
            mapElement.dataset.lat || latInput?.value
        );

        let lng = parseFloat(
            mapElement.dataset.lng || lngInput?.value
        );

        // Default location: Bengaluru
        if (!Number.isFinite(lat) || !Number.isFinite(lng)) {
            lat = 12.9716;
            lng = 77.5946;
        }

        const map = L.map(mapElement).setView(
            [lat, lng],
            mapElement.dataset.lat ? 15 : 11
        );

        addMapTiles(map);

        let pin = null;

        // Show existing complaint location
        if (mapElement.dataset.lat) {
            pin = L.marker([lat, lng]).addTo(map);
        }

        // ==========================================
        // SELECT LOCATION
        // ==========================================

        function setLocation(latitude, longitude) {
            if (pin) {
                pin.setLatLng([latitude, longitude]);
            } else {
                pin = L.marker([latitude, longitude]).addTo(map);
            }

            if (latInput) {
                latInput.value = latitude.toFixed(6);
            }

            if (lngInput) {
                lngInput.value = longitude.toFixed(6);
            }

            if (coordsElement) {
                coordsElement.textContent =
                    "Selected: " +
                    latitude.toFixed(5) +
                    ", " +
                    longitude.toFixed(5);
            }
        }

        // ==========================================
        // CLICK ON MAP TO SELECT LOCATION
        // ==========================================

        if (mapElement.dataset.edit) {
            map.on("click", function (event) {
                setLocation(
                    event.latlng.lat,
                    event.latlng.lng
                );
            });

            // ==========================================
            // USE CURRENT LOCATION
            // ==========================================

            const geoButton = document.getElementById("geo");

            geoButton?.addEventListener("click", function () {
                if (!navigator.geolocation) {
                    alert(
                        "Location unavailable. Enter locality manually."
                    );
                    return;
                }

                navigator.geolocation.getCurrentPosition(
                    function (position) {
                        const latitude = position.coords.latitude;
                        const longitude = position.coords.longitude;

                        setLocation(latitude, longitude);

                        map.setView(
                            [latitude, longitude],
                            16
                        );
                    },
                    function () {
                        alert(
                            "Location permission denied. Use the map or locality field."
                        );
                    },
                    {
                        enableHighAccuracy: true,
                        timeout: 15000,
                        maximumAge: 0
                    }
                );
            });
        }

        setTimeout(function () {
            map.invalidateSize();
        }, 200);
    }

    // ==========================================
    // OFFICER COMPLAINT MAP
    // ==========================================

    const officerMapElement =
        document.getElementById("officerMap");

    if (officerMapElement && window.L) {
        const officerMap = L.map(officerMapElement).setView(
            [12.9716, 77.5946],
            11
        );

        addMapTiles(officerMap);

        // Fetch complaint locations
        fetch("/api/map")
            .then(function (response) {
                if (!response.ok) {
                    throw new Error("Unable to load map data");
                }

                return response.json();
            })
            .then(function (items) {
                if (!Array.isArray(items)) {
                    return;
                }

                const markers = [];

                items.forEach(function (item) {
                    const latitude = Number(item.lat);
                    const longitude = Number(item.lng);

                    if (
                        !Number.isFinite(latitude) ||
                        !Number.isFinite(longitude)
                    ) {
                        return;
                    }

                    const marker = L.marker([
                        latitude,
                        longitude
                    ]).addTo(officerMap);

                    // Safely display complaint information
                    const popup = document.createElement("div");

                    popup.textContent =
                        String(item.ref || "") +
                        " — " +
                        String(item.title || "");

                    marker.bindPopup(popup);

                    markers.push(marker);
                });

                // Fit map to complaint locations
                if (markers.length > 0) {
                    const group = L.featureGroup(markers);

                    officerMap.fitBounds(
                        group.getBounds().pad(0.2),
                        { maxZoom: 15 }
                    );
                }
            })
            .catch(function (error) {
                console.error(
                    "Officer map loading error:",
                    error
                );
            });

        setTimeout(function () {
            officerMap.invalidateSize();
        }, 200);
    }

    // ==========================================
    // AI DEPARTMENT SUGGESTION
    // ==========================================

    const suggestButton =
        document.getElementById("suggest");

    suggestButton?.addEventListener(
        "click",
        async function () {
            const resultElement =
                document.getElementById("aiResult");

            if (!resultElement) {
                return;
            }

            resultElement.textContent =
                "Checking suggestions...";

            try {
                const csrfInput = document.querySelector(
                    '[name="csrf_token"]'
                );

                const titleInput = document.querySelector(
                    '[name="title"]'
                );

                const descriptionInput =
                    document.getElementById("description");

                if (!csrfInput) {
                    throw new Error("CSRF token missing");
                }

                const title = titleInput?.value || "";
                const description =
                    descriptionInput?.value || "";

                const response = await fetch(
                    "/api/assistant",
                    {
                        method: "POST",
                        headers: {
                            "Content-Type": "application/json",
                            "X-CSRFToken": csrfInput.value
                        },
                        body: JSON.stringify({
                            text: title + " " + description
                        })
                    }
                );

                if (!response.ok) {
                    throw new Error(
                        "AI suggestion request failed"
                    );
                }

                const data = await response.json();

                resultElement.textContent =
                    "Suggested department: " +
                    data.department +
                    ". " +
                    data.explanation +
                    ". You can keep your chosen category.";
            } catch (error) {
                console.error(
                    "AI suggestion error:",
                    error
                );

                resultElement.textContent =
                    "Suggestions unavailable. Manual reporting still works.";
            }
        }
    );
})();
