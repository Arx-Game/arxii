-- A name without its accents, and the indexes that find one (#6285).
--
-- Applied by migration 0271 and listed in tools/build_schema.py's SQL_FILES. The lookups
-- plain_iexact and plain_icontains (core/plain_names.py) call the function on both sides,
-- and its letters are that module's own: core_management/tests/test_lookup_indexes.py
-- compares the two.
CREATE OR REPLACE FUNCTION arxii_plain_name(name text) RETURNS text
    LANGUAGE sql IMMUTABLE STRICT PARALLEL SAFE AS $plain$
    SELECT pg_catalog.translate(
        pg_catalog.upper(name),
        'ÀÁÂÃÄÅàáâãäåĀāĂăĄąǍǎǞǟǠǡǺǻȀȁȂȃȦȧḀḁẠạẢảẤấẦầẨẩẪẫẬậẮắẰằẲẳẴẵẶặḂḃḄḅḆḇÇçĆćĈĉ'
         || 'ĊċČčḈḉĎďḊḋḌḍḎḏḐḑḒḓÈÉÊËèéêëĒēĔĕĖėĘęĚěȄȅȆȇȨȩḔḕḖḗḘḙḚḛḜḝẸẹẺẻẼẽẾếỀềỂểỄễỆệḞḟ'
         || 'ĜĝĞğĠġĢģǦǧǴǵḠḡĤĥȞȟḢḣḤḥḦḧḨḩḪḫẖÌÍÎÏìíîïĨĩĪīĬĭĮįİǏǐȈȉȊȋḬḭḮḯỈỉỊịĴĵǰĶķǨǩḰḱḲ'
         || 'ḳḴḵĹĺĻļĽľḶḷḸḹḺḻḼḽḾḿṀṁṂṃÑñŃńŅņŇňǸǹṄṅṆṇṈṉṊṋÒÓÔÕÖòóôõöŌōŎŏŐőƠơǑǒǪǫǬǭȌȍȎȏȪ'
         || 'ȫȬȭȮȯȰȱṌṍṎṏṐṑṒṓỌọỎỏỐốỒồỔổỖỗỘộỚớỜờỞởỠỡỢợṔṕṖṗŔŕŖŗŘřȐȑȒȓṘṙṚṛṜṝṞṟŚśŜŝŞşŠšȘ'
         || 'șṠṡṢṣṤṥṦṧṨṩŢţŤťȚțṪṫṬṭṮṯṰṱẗÙÚÛÜùúûüŨũŪūŬŭŮůŰűŲųƯưǓǔǕǖǗǘǙǚǛǜȔȕȖȗṲṳṴṵṶṷṸṹ'
         || 'ṺṻỤụỦủỨứỪừỬửỮữỰựṼṽṾṿŴŵẀẁẂẃẄẅẆẇẈẉẘẊẋẌẍÝýÿŶŷŸȲȳẎẏẙỲỳỴỵỶỷỸỹŹźŻżŽžẐẑẒẓẔẕ',
        'AAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAABBBBBBCCCCCC'
         || 'CCCCCCDDDDDDDDDDDDEEEEEEEEEEEEEEEEEEEEEEEEEEEEEEEEEEEEEEEEEEEEEEEEEEFF'
         || 'GGGGGGGGGGGGGGHHHHHHHHHHHHHHHIIIIIIIIIIIIIIIIIIIIIIIIIIIIIIIJJJKKKKKKK'
         || 'KKKLLLLLLLLLLLLLLMMMMMMNNNNNNNNNNNNNNNNNNOOOOOOOOOOOOOOOOOOOOOOOOOOOOO'
         || 'OOOOOOOOOOOOOOOOOOOOOOOOOOOOOOOOOOOOOOOPPPPRRRRRRRRRRRRRRRRRRSSSSSSSSS'
         || 'SSSSSSSSSSSTTTTTTTTTTTTTTTUUUUUUUUUUUUUUUUUUUUUUUUUUUUUUUUUUUUUUUUUUUU'
         || 'UUUUUUUUUUUUUUUUVVVVWWWWWWWWWWWWWXXXXYYYYYYYYYYYYYYYYYYYZZZZZZZZZZZZ'
    )
$plain$;

-- A whole name (plain_iexact).
CREATE INDEX IF NOT EXISTS arxii_persona_name_plain_idx
    ON arxii_persona (arxii_plain_name(name));
CREATE INDEX IF NOT EXISTS objects_objectdb_key_plain_idx
    ON objects_objectdb (arxii_plain_name(db_key));

-- Part of a name (plain_icontains). pg_trgm is installed by lookup_indexes_forward.sql.
CREATE INDEX IF NOT EXISTS arxii_persona_name_plain_trgm_idx
    ON arxii_persona USING gin (arxii_plain_name(name) gin_trgm_ops);
CREATE INDEX IF NOT EXISTS arxii_kinsperson_name_plain_trgm_idx
    ON arxii_kinsperson USING gin (arxii_plain_name(name) gin_trgm_ops);
CREATE INDEX IF NOT EXISTS objects_objectdb_key_plain_trgm_idx
    ON objects_objectdb USING gin (arxii_plain_name(db_key) gin_trgm_ops);
