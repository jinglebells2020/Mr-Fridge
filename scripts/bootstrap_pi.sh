#!/usr/bin/env bash
set -euo pipefail

script_dir="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)"
project_dir="$(cd -- "${script_dir}/.." && pwd)"
venv_dir="${project_dir}/.venv"
service_user="${MR_FRIDGE_SERVICE_USER:-mrfridge}"

python3 -m venv --system-site-packages "${venv_dir}"
"${venv_dir}/bin/python" -m pip install --upgrade pip
"${venv_dir}/bin/python" -m pip install "${project_dir}"
install -d -m 0700 "${project_dir}/data" "${project_dir}/captures"

if [[ ! -f "${project_dir}/.env" ]]; then
  cp "${project_dir}/.env.example" "${project_dir}/.env"
fi
if [[ -f "${project_dir}/.env" ]]; then
  chmod 0600 "${project_dir}/.env"
fi

if [[ "$(id -u)" -eq 0 ]]; then
  if ! id "${service_user}" >/dev/null 2>&1; then
    echo "Dedicated service account '${service_user}' does not exist." >&2
    echo "Create it first, or set MR_FRIDGE_SERVICE_USER to the account used by systemd." >&2
    exit 1
  fi
  hardware_groups=()
  for candidate_group in dialout video render gpio; do
    if getent group "${candidate_group}" >/dev/null; then
      hardware_groups+=("${candidate_group}")
    fi
  done
  if (( ${#hardware_groups[@]} )); then
    hardware_group_list="$(IFS=,; echo "${hardware_groups[*]}")"
    usermod --append --groups "${hardware_group_list}" "${service_user}"
  fi
  service_group="$(id -gn "${service_user}")"
  chown "${service_user}:${service_group}" "${project_dir}/data" "${project_dir}/captures"
  if [[ -f "${project_dir}/.env" ]]; then
    chown "${service_user}:${service_group}" "${project_dir}/.env"
  fi
elif [[ "$(id -un)" != "${service_user}" ]]; then
  echo "Warning: run as '${service_user}' (or root) so runtime files belong to the systemd account." >&2
fi

echo "Bootstrap complete. Edit ${project_dir}/.env, then run:"
echo "  cd ${project_dir} && ${venv_dir}/bin/mr-fridge"
