-- Addon Forge, boss_fight fixture (REQUIREMENTS.md FR-10.8; SECURITY.md SC-013, SC-014).
-- Forge's own creature "Forge Test Boss" (deDE "Forge-Testboss"), entry 9500001. It has no AI
-- script and no ScriptName: only Forge's server script realm/lua_scripts/forge_boss_fight.lua
-- steers it. INSERT IGNORE: an existing row is never changed, nothing is deleted.
-- Faction 14 (monster), level 80, rank 3 (boss), mage class (mana for its casts), almost no melee
-- damage (DamageModifier 0.01), no health regeneration, no loot (lootid 0).
-- The fixture runs each statement on its own; a new entry needs one worldserver restart.
INSERT IGNORE INTO creature_template
  (entry, name, subname, minlevel, maxlevel, faction, `rank`, type, unit_class,
   DamageModifier, HealthModifier, RegenHealth, AIName, ScriptName)
  VALUES (9500001, 'Forge Test Boss', 'Addon Forge', 80, 80, 14, 3, 6, 8, 0.01, 50, 0, '', '');
INSERT IGNORE INTO creature_template_model
  (CreatureID, Idx, CreatureDisplayID, DisplayScale, Probability, VerifiedBuild)
  VALUES (9500001, 0, 31119, 1, 1, 12340);
INSERT IGNORE INTO creature_template_locale
  (entry, locale, Name, Title, VerifiedBuild)
  VALUES (9500001, 'deDE', 'Forge-Testboss', 'Addon Forge', 12340);
