-- Offline layout spec for ForgeExample (DESIGN.md, REQUIREMENTS.md FR-2.11).
test("the example window holds its label", function()
    expect("ForgeExampleFrame").toBeShown()
    expect(forge.findText("Addon Forge 3.3.5a")).toBeTruthy()
    expect(forge.layoutIssues("ForgeExampleFrame")).toEqual({})
    forge.sketch("example", "ForgeExampleFrame")
end)

test("/forgeexample toggles the window", function()
    forge.slash("/forgeexample")
    expect("ForgeExampleFrame").toBeHidden()
    forge.slash("/forgeexample")
    expect("ForgeExampleFrame").toBeShown()
end)
