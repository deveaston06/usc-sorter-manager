frappe.pages["led-rpc-test"].on_page_load = function (wrapper) {
	const page = frappe.ui.make_app_page({
		parent: wrapper,
		title: "Master RPC & Hardware Testing",
		single_column: true,
	});

	const state = {
		hosts: [],
		selectedHost: null,
		selectedDeviceName: null,
		containers: [],
		selectedUdids: new Set(),
		allPsaActive: false,
	};

	const $root = $(`
		<div class="usc-rpc-master p-4" style="max-width: 1100px;">
			<div class="card p-4 mb-4">
				<h5 class="mb-3">1. Target Host & Containers (Filtered by <code>current_host</code>)</h5>
				<div class="row">
					<div class="col-md-6 mb-3">
						<label class="form-label">USC Sorter Host</label>
						<select class="form-control" id="usc-host-select">
							<option value="">Loading hosts...</option>
						</select>
						<small class="text-muted d-block mt-1">
							Resolved Device Name: <strong id="usc-resolved-device-name">—</strong>
						</small>
					</div>
					<div class="col-md-6 mb-3">
						<label class="form-label">Drawer Address (for <code>alltinypsa</code>)</label>
						<input type="text" class="form-control" id="usc-drawer-addr" placeholder="e.g. 0x01 or drawer_1" />
					</div>
				</div>

				<div class="d-flex justify-content-between align-items-center mb-2">
					<label class="form-label mb-0">Containers on Selected Host (UDID Match)</label>
					<div>
						<button class="btn btn-xs btn-default" id="usc-select-all-udids">Select All</button>
						<button class="btn btn-xs btn-default" id="usc-clear-udids">Clear</button>
						<button class="btn btn-xs btn-default" id="usc-refresh-containers">Refresh</button>
					</div>
				</div>
				<div id="usc-container-list" class="border rounded p-3 bg-light" style="max-height: 240px; overflow-y: auto;">
					<span class="text-muted">Select a USC Sorter Host to load its containers.</span>
				</div>
			</div>

			<div class="card p-4 mb-4">
				<h5 class="mb-3">2. RPC Testing Tools</h5>
				<div class="d-flex flex-wrap gap-2" style="gap: 12px;">
					<button class="btn btn-primary" id="btn-test-leds">
						Test LEDs (<code>testleds</code>)
					</button>
					<button class="btn btn-warning" id="btn-toggle-all-psa">
						Toggle All PSA (<code>alltinypsa</code>)
					</button>
				</div>
			</div>

			<div class="card p-4">
				<h5 class="mb-2">RPC Payload & Response Log</h5>
				<pre id="usc-rpc-log" class="bg-dark text-light p-3 rounded" style="min-height: 160px; max-height: 320px; overflow-y: auto;">Ready.</pre>
			</div>
		</div>
	`).appendTo(page.main);

	function appendLog(title, data) {
		const ts = new Date().toLocaleTimeString();
		const entry = `[${ts}] ${title}\n${JSON.stringify(data, null, 2)}\n`;
		const $log = $root.find("#usc-rpc-log");
		const prev = $log.text() === "Ready." ? "" : $log.text() + "\n";
		$log.text(prev + entry);
		$log.scrollTop($log[0].scrollHeight);
	}

    function escapeAttr(val) {
        return frappe.utils
            .escape_html(String(val ?? ""))
            .replace(/"/g, "&quot;")
            .replace(/'/g, "&#39;");
    }

	function renderContainers() {
		const $list = $root.find("#usc-container-list");
		$list.empty();

		if (!state.selectedHost) {
			$list.html('<span class="text-muted">Select a USC Sorter Host to load its containers.</span>');
			return;
		}

		if (!state.containers.length) {
			$list.html(`<span class="text-muted">No USC Container records have <code>current_host</code> = "${frappe.utils.escape_html(state.selectedHost)}".</span>`);
			return;
		}

		state.containers.forEach((c) => {
			const udid = c.udid || c.name;
			const checked = state.selectedUdids.has(udid) ? "checked" : "";
			const itemLabel = c.item_code ? ` — ${c.item_code}${c.item_name ? ` (${c.item_name})` : ""}` : "";
			const row = $(`
				<div class="form-check mb-1">
					<input class="form-check-input usc-udid-cb" type="checkbox" value="${escapeAttr(udid)}" id="udid-${escapeAttr(udid)}" ${checked}>
					<label class="form-check-label" for="udid-${escapeAttr(udid)}">
						<strong>${frappe.utils.escape_html(udid)}</strong>${frappe.utils.escape_html(itemLabel)}
					</label>
				</div>
			`);
			$list.append(row);
		});

		$root.find(".usc-udid-cb").on("change", function () {
			const val = $(this).val();
			if (this.checked) {
				state.selectedUdids.add(val);
			} else {
				state.selectedUdids.delete(val);
			}
		});
	}

	async function loadContainersForHost(hostName) {
		state.selectedUdids.clear();
		state.containers = [];
		if (!hostName) {
			renderContainers();
			return;
		}
		const res = await frappe.call({
			method: "usc_sorter_manager.api.get_containers_for_host",
			args: { host_name: hostName },
		});
		state.containers = res.message || [];
		renderContainers();
	}

    function formatFrappeError(err) {
        if (!err) return "Unknown error";
        let serverMsg = "";
        if (err.responseJSON && err.responseJSON._server_messages) {
            try {
                const msgs = JSON.parse(err.responseJSON._server_messages);
                serverMsg = msgs.map((m) => {
                    try { return JSON.parse(m).message || m; } catch (_) { return m; }
                }).join("; ");
            } catch (_) {}
        }
        return {
            status: err.status || null,
            statusText: err.statusText || null,
            message: serverMsg || (err.responseJSON && (err.responseJSON.exception || err.responseJSON.message)) || err.message || null,
            rawResponse: err.responseText ? err.responseText.slice(0, 500) : null,
        };
    }

    async function loadHosts() {
		const $select = $root.find("#usc-host-select");
		$select.html('<option value="">Loading hosts...</option>');

		try {
			const res = await frappe.call({
				method: "usc_sorter_manager.api.get_sorter_hosts",
			});
			state.hosts = Array.isArray(res.message) ? res.message : [];
			$select.empty();

			if (!state.hosts.length) {
				$select.append('<option value="">No USC Sorter Host records found</option>');
				appendLog("Warning", "get_sorter_hosts returned 0 records.");
				return;
			}

			$select.append('<option value="">-- Select USC Sorter Host --</option>');
			state.hosts.forEach((h) => {
				const label = `${h.host_name} (Device: ${h.device_name}${h.warehouse ? `, ${h.warehouse}` : ""})`;
				$select.append(
					`<option value="${escapeAttr(h.host_name)}" data-device="${escapeAttr(h.device_name)}">${frappe.utils.escape_html(label)}</option>`
				);
			});
		} catch (err) {
			$select.html('<option value="">Error loading hosts</option>');
            appendLog("Error loading hosts", formatFrappeError(err));
		}
	}

	$root.find("#btn-all-tiny-psa").on("click", async function () {
		const drawerAddr = ($root.find("#usc-drawer-addr").val() || "").trim();
		const params = {};
		if (drawerAddr) {
			params.drawer_addr = drawerAddr;
		}
		await dispatchRpc("alltinypsa", params);
	});

	async function dispatchRpc(method, params) {
		if (!state.selectedHost) {
			frappe.msgprint(__("Please select a USC Sorter Host first."));
			return;
		}
		try {
			const res = await frappe.call({
				method: "usc_sorter_manager.api.send_sorter_rpc",
				args: {
					host_name: state.selectedHost,
					method: method,
					params: params,
				},
			});
			appendLog(`Sent ${method} -> ${state.selectedDeviceName}`, res.message);
			frappe.show_alert({ message: __("RPC {0} sent to {1}", [method, state.selectedDeviceName]), indicator: "green" });
		} catch (err) {
			appendLog(`Error sending ${method}`, err);
		}
	}

	$root.find("#usc-host-select").on("change", async function () {
		const hostName = $(this).val();
		const deviceName = $(this).find("option:selected").data("device") || "";
		state.selectedHost = hostName || null;
		state.selectedDeviceName = deviceName || null;
		$root.find("#usc-resolved-device-name").text(state.selectedDeviceName || "—");
		await loadContainersForHost(state.selectedHost);
	});

	$root.find("#usc-select-all-udids").on("click", function () {
		state.containers.forEach((c) => state.selectedUdids.add(c.udid || c.name));
		renderContainers();
	});

	$root.find("#usc-clear-udids").on("click", function () {
		state.selectedUdids.clear();
		renderContainers();
	});

	$root.find("#usc-refresh-containers").on("click", async function () {
		await loadContainersForHost(state.selectedHost);
	});

	$root.find("#btn-test-leds").on("click", async function () {
		const targets = Array.from(state.selectedUdids);
		if (!targets.length) {
			frappe.msgprint(__("Select at least one container UDID to test LEDs."));
			return;
		}
		await dispatchRpc("testleds", { targets: targets });
	});

	$root.find("#btn-toggle-all-psa").on("click", async function () {
		state.allPsaActive = !state.allPsaActive;
		const drawerAddr = ($root.find("#usc-drawer-addr").val() || "").trim();
		const params = {};
		if (drawerAddr) {
			params.drawer_addr = drawerAddr;
		}
		params.enabled = state.allPsaActive;
		await dispatchRpc("toggleallpsa", params);
	});

	loadHosts();
};