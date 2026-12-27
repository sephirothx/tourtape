"""The template for Unraid. The tests of the image also make their containers from it."""

from xml.etree import ElementTree

from tests.harness import ROOT

# What https://ca.unraid.net/submit/help/xml-field-reference allows.
MODES = {"Path": {"rw", "ro"}, "Port": {"tcp", "udp"}, "Variable": {""}}
ATTRIBUTES = {
    *("Name", "Target", "Default", "Mode", "Description"),
    *("Type", "Display", "Required", "Mask"),
}


def test_the_template_has_what_unraid_expects():
    template = ElementTree.parse(ROOT / "unraid/tourtape.xml").getroot()

    assert (template.tag, template.get("version")) == ("Container", "2")
    for field in ("Name", "Repository", "Overview", "Project", "Support", "Category"):
        assert template.findtext(field), field
    assert template.findtext("Privileged") == "false"
    configs = list(template.iter("Config"))
    for config in configs:
        assert set(config.keys()) == ATTRIBUTES
        assert config.get("Mode") in MODES[config.get("Type")]
        assert config.get("Display") in ("always", "advanced")
        assert {config.get("Required"), config.get("Mask")} <= {"true", "false"}
        assert (config.text or "") == config.get("Default")
    assert len([config for config in configs if config.get("Type") == "Path"]) == 1
    [port] = [config.get("Target") for config in configs if config.get("Type") == "Port"]
    assert template.findtext("WebUI") == f"http://[IP]:[PORT:{port}]/"
