-- Addon Forge, master_loot and boe_loot fixtures (REQUIREMENTS.md FR-10.22; SECURITY.md SC-013, SC-014).
-- Forge's own loot bosses: the fixtures kill a boss, not trash, so addons that track only boss
-- loot can be tested. INSERT IGNORE: an existing row is never changed, nothing is deleted.
-- Faction 14 (monster), level 80, rank 3 (boss: UnitClassification "worldboss"), almost no melee
-- damage (DamageModifier 0.01), no AI script and no script name. Each drops one item at 100 %
-- and nothing else, so the first kill is always good.
-- The fixture runs each statement on its own; a new entry needs one worldserver restart.
INSERT IGNORE INTO creature_template
  (entry, name, subname, minlevel, maxlevel, faction, `rank`, type, unit_class,
   DamageModifier, HealthModifier, RegenHealth, lootid, AIName, ScriptName)
  VALUES (9500002, 'Forge Loot Boss', 'Addon Forge', 80, 80, 14, 3, 6, 1, 0.01, 1, 0, 9500002, '', '');
INSERT IGNORE INTO creature_template
  (entry, name, subname, minlevel, maxlevel, faction, `rank`, type, unit_class,
   DamageModifier, HealthModifier, RegenHealth, lootid, AIName, ScriptName)
  VALUES (9500003, 'Forge BoE Boss', 'Addon Forge', 80, 80, 14, 3, 6, 1, 0.01, 1, 0, 9500003, '', '');
INSERT IGNORE INTO creature_template_model
  (CreatureID, Idx, CreatureDisplayID, DisplayScale, Probability, VerifiedBuild)
  VALUES (9500002, 0, 31119, 1, 1, 12340);
INSERT IGNORE INTO creature_template_model
  (CreatureID, Idx, CreatureDisplayID, DisplayScale, Probability, VerifiedBuild)
  VALUES (9500003, 0, 31119, 1, 1, 12340);
INSERT IGNORE INTO creature_template_locale
  (entry, locale, Name, Title, VerifiedBuild)
  VALUES (9500002, 'deDE', 'Forge-Beuteboss', 'Addon Forge', 12340);
INSERT IGNORE INTO creature_template_locale
  (entry, locale, Name, Title, VerifiedBuild)
  VALUES (9500003, 'deDE', 'Forge-BoE-Boss', 'Addon Forge', 12340);
INSERT IGNORE INTO creature_loot_template
  (Entry, Item, Reference, Chance, QuestRequired, LootMode, GroupId, MinCount, MaxCount, Comment)
  VALUES (9500002, 20513, 0, 100, 0, 1, 0, 1, 1, 'Addon Forge: Abyssal Crest');
INSERT IGNORE INTO creature_loot_template
  (Entry, Item, Reference, Chance, QuestRequired, LootMode, GroupId, MinCount, MaxCount, Comment)
  VALUES (9500003, 17922, 0, 100, 0, 1, 0, 1, 1, 'Addon Forge: Lionfur Armor');
