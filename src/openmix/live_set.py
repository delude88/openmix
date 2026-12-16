"""Experimental, copy-only Live 12 adapter. Reuse an existing bypassed chain."""

import gzip
import xml.etree.ElementTree as ET
from pathlib import Path

from .reference import compare
from .shape import VOICES, infer, main_settings, settings

DEVICES = "DeviceChain/DeviceChain/Devices"
MODES = {"highpass": 1, "bell": 3, "shelf": 5, "lowpass": 6}


def put(node, key, value):
    element = node.find(key)
    if element is None or "Value" not in element.attrib:
        raise ValueError(f"Unsupported Live layout at {node.tag}/{key}")
    element.set("Value", str(value).lower() if isinstance(value, bool) else str(value))


def controls(device, name, **values):
    put(device, "UserName", f"OpenMix · {name}")
    put(device, "On/Manual", True)
    for k, v in values.items():
        put(device, k + "/Manual", v)


def dynamics(device, spec):
    controls(
        device,
        "Dynamics",
        Threshold=10 ** (spec["threshold_db"] / 20),
        Ratio=spec["ratio"],
        Attack=spec["attack_ms"],
        Release=spec["release_ms"],
        Gain=spec["output_db"],
        GainCompensation=False,
        DryWet=1,
        Knee=8,
        Model=1,
        SideListen=False,
        AutoReleaseControlOnOff=False,
        SideChainEq_On=False,
    )
    put(device, "SideChain/OnOff/Manual", False)


def apply_chain(chain, spec):
    eq, comp, room = chain
    put(eq, "Mode", 0)
    put(eq, "AuditionOnOff", False)
    controls(eq, spec["role"], GlobalGain=0, Scale=1)
    for i in range(8):
        prefix = f"Bands.{i}/ParameterA/"
        enabled = i < len(spec["eq"])
        put(eq, prefix + "IsOn/Manual", enabled)
        if enabled:
            kind, hz, db, q = spec["eq"][i]
            for k, v in zip(("Mode", "Freq", "Gain", "Q"), (MODES[kind], hz, db, q)):
                put(eq, prefix + k + "/Manual", v)
    dynamics(comp, spec["compressor"])
    r = spec["reverb"]
    controls(
        room,
        r["depth"],
        MixDirect=r["wet_percent"] / 100,
        PreDelay=r["predelay_ms"],
        DecayTime=r["decay_ms"],
        RoomSize=r["size"],
        ShelfHiFreq=r["damping_hz"],
        ShelfHighOn=True,
        ShelfLowOn=True,
        ShelfLoFreq=220,
        FreezeOn=False,
    )


def checked_chain(track, name, kinds, automated):
    devices = track.find(DEVICES)
    chain = list(devices)[-len(kinds) :] if devices is not None else []
    if [d.tag for d in chain] != kinds:
        raise ValueError(f"{name} must end in {' / '.join(kinds)}")
    if track.find("Freeze[@Value='true']") is not None:
        raise ValueError(f"Frozen track: {name}")
    for d in chain:
        if d.find("On/Manual[@Value='false']") is None:
            raise ValueError(f"Bypass the dedicated processing slots on {name} first.")
        if any(v.get("Id") in automated for v in d.iter() if v.tag.endswith("Target")):
            raise ValueError(f"Automated processing slot on {name}.")
    return chain


def parse_roles(entries):
    roles = {}
    for entry in entries:
        name, _, role = entry.rpartition("=")
        if not name or name in roles or role not in {*VOICES, "skip"}:
            raise ValueError(
                f"Use a unique GROUP=ROLE with one of {', '.join(VOICES)}, skip."
            )
        roles[name] = role
    return roles


def shape(
    source: Path,
    mix: Path,
    reference: Path,
    out: Path | None = None,
    roles=(),
    main=False,
) -> dict:
    if source.suffix.lower() != ".als":
        raise ValueError("Choose a Live 12 .als source.")
    if out is not None:
        if (
            out.suffix.lower() != ".als"
            or out.parent.resolve() != source.resolve().parent
        ):
            raise ValueError(
                "Choose a new sibling .als to preserve relative media paths."
            )
        if out.exists():
            raise FileExistsError(out)
    overrides = parse_roles(roles)
    try:
        with gzip.open(source, "rb") as f:
            root = ET.parse(f).getroot()
    except (ET.ParseError, EOFError) as exc:
        raise ValueError("Invalid Live set.") from exc
    doc = root.find("LiveSet")
    if doc is None or not root.get("MinorVersion", "").startswith("12."):
        raise ValueError("Expected a Live 12 set.")
    automated = {e.get("Value") for e in doc.iter("PointeeId") if e.get("Value")}
    groups = {}
    skipped = []
    seen = set()
    for track in doc.findall("Tracks/GroupTrack"):
        element = track.find("Name/EffectiveName")
        name = element.get("Value", "") if element is not None else ""
        role = overrides.get(name, infer(name))
        if role in (None, "skip"):
            skipped.append(name)
            continue
        if name in seen:
            raise ValueError(f"Duplicate target group: {name}")
        seen.add(name)
        groups[name] = (
            role,
            checked_chain(track, name, ["Eq8", "Compressor2", "Reverb"], automated),
        )
    missing = overrides.keys() - seen - set(skipped)
    if missing:
        raise ValueError(f"Unknown groups: {sorted(missing)}")
    if not groups:
        raise ValueError("No matching groups. Supply --role GROUP=ROLE.")
    if main:
        bus = doc.find("MainTrack")
        if bus is None:
            raise ValueError("Missing Main track.")
        master = checked_chain(bus, "Main", ["Compressor2"], automated)[0]
    analysis = compare(mix, reference)
    if analysis["mean_absolute_band_delta_db"] is None:
        raise ValueError("No common bands with usable energy.")
    plans = {}
    for name, (role, chain) in groups.items():
        plans[name] = settings(role, analysis)
        apply_chain(chain, plans[name])
    glue = main_settings(analysis) if main else None
    if main:
        dynamics(master, glue)
    if out is not None:
        payload = gzip.compress(
            ET.tostring(root, encoding="utf-8", xml_declaration=True), mtime=0
        )
        with out.open("xb") as f:
            f.write(payload)
    return {
        "analysis": analysis,
        "groups": plans,
        "skipped": skipped,
        "main": glue,
        "output": str(out) if out is not None else None,
    }
