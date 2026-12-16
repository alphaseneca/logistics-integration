"""Validation for outbound integration URLs to prevent non-HTTP schemes and SSRF."""

import ipaddress
import re
import socket
from urllib.parse import urlparse

import frappe
from frappe import _

UNSAFE_HOST_SUFFIXES = (".localhost", ".local", ".internal")
TEST_DOMAIN_SUFFIXES = (".test", ".example")


def _validate_ip(ip, *, block_private: bool, label: str, exc: type[Exception]) -> None:
	ip = getattr(ip, "ipv4_mapped", None) or ip
	if ip.is_loopback or ip.is_link_local or ip.is_unspecified or ip.is_multicast or ip.is_reserved:
		raise exc(_("{0} cannot target a local or reserved IP address").format(label))
	if block_private and ip.is_private:
		raise exc(_("{0} cannot target a private IP address").format(label))


def _resolve_and_validate_host(
	host: str, *, block_private: bool, allow_unresolved: bool, label: str, exc: type[Exception]
) -> None:
	try:
		records = socket.getaddrinfo(host, None)
	except socket.gaierror:
		if allow_unresolved or (frappe.flags.in_test and host.endswith(TEST_DOMAIN_SUFFIXES)):
			return
		raise exc(_("{0} host could not be resolved").format(label)) from None

	for record in records:
		raw_ip = (record[4][0] or "").split("%", 1)[0]
		try:
			ip = ipaddress.ip_address(raw_ip)
		except ValueError:
			continue
		_validate_ip(ip, block_private=block_private, label=label, exc=exc)


def validate_external_url(
	url: str | None,
	*,
	require_https: bool = False,
	block_private: bool = False,
	allow_placeholders: bool = False,
	allow_unresolved: bool = False,
	label: str = "URL",
	exc: type[Exception] = frappe.ValidationError,
) -> str:
	"""Validate an outbound URL against allowed schemes, unsafe hosts, and resolved IPs."""
	value = (url or "").strip()
	if not value:
		return value

	parsed = urlparse(value)
	schemes = ("https",) if require_https else ("http", "https")
	if parsed.scheme.lower() not in schemes:
		expected = "https://" if require_https else "http:// or https://"
		raise exc(_("{0} must start with {1}").format(label, expected))

	if not parsed.netloc or not parsed.hostname:
		raise exc(_("{0} is not a valid URL").format(label))

	if parsed.username or parsed.password:
		raise exc(_("{0} cannot contain embedded credentials").format(label))

	host = parsed.hostname.lower().rstrip(".")
	has_placeholders = "{" in host or "}" in host
	if not allow_placeholders and has_placeholders:
		raise exc(_("{0} is not a valid URL").format(label))

	check_host = re.sub(r"\{[^}]+\}", "a", host) if (allow_placeholders and has_placeholders) else host
	if check_host in ("localhost", "localhost.localdomain") or check_host.endswith(UNSAFE_HOST_SUFFIXES):
		raise exc(_("{0} cannot target a local or internal address").format(label))

	try:
		ip = ipaddress.ip_address(check_host)
	except ValueError:
		if allow_placeholders and has_placeholders:
			return value
		_resolve_and_validate_host(
			check_host,
			block_private=block_private,
			allow_unresolved=allow_unresolved,
			label=label,
			exc=exc,
		)
		return value

	_validate_ip(ip, block_private=block_private, label=label, exc=exc)
	return value
