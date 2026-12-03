# PPTX-Specific Capability And PresentationML Inventory

This inventory contains only presentation-specific behavior. DrawingML geometry, text, paint,
effects, tables, charts, media, packaging, HTML serialization, and fidelity infrastructure belong
in [`inventory-shared.md`](inventory-shared.md), even when PPTX is their first consumer.

Use the shared inventory’s status vocabulary. A row is “verified both” only when executable
evidence covers both conversion directions and the round-trip path.

## Current PresentationML Capability Matrix

Audited on **2026-08-03**.

| Capability | HTML/CSS -> PPTX | PPTX -> HTML/CSS | Evidence | Main remaining work |
|---|---|---|---|---|
| Presentation package, slide order, and visual IDs | Native with private identity extension and mandatory core package validation | Native with extension or `cNvPr` fallback provenance | package-validator unit suite + `cap:node-identity` (both) + 7 real decks | sections/custom shows where useful, strict/nonstandard packages and full XSD validation |
| Slide dimensions | Native | Native | integration | mixed-size output policy and repeated-round-trip proof |
| Slide creation and relationships | Native; builder rejects missing/duplicate/dangling package graphs and invalid core structure | Native | package-validator unit suite + all capability/re-emission gates | full ECMA XSD validation and deterministic source relationship preservation |
| Slide backgrounds | Native subset | Native subset | `cap:transition-bg` (both) | theme/style-matrix backgrounds, image/pattern variants, inheritance |
| Themes | Partial generated default; restores an attached chart's ambient source theme | Native/partial read | unit + chart real deck | general source-theme authoring, multiple-theme policy, scheme refs, format scheme and full inheritance |
| Masters and layouts | Fixed generated baseline | Native/partial read, including placeholder body-property inheritance | unit/integration + chart real deck | author arbitrary masters/layouts and preserve them through round trips |
| Placeholders | Gap on authoring | Native/partial read for geometry, runs, field runs, inherited paragraph alignment and body properties | unit + chart real deck | public/IR model, create placeholders and preserve the full inheritance chain without flattening |
| Slide inheritance | Gap/flattened output | Partial/native resolution | unit only | complete slide -> layout -> master -> theme cascade and source-reference retention |
| Transitions | Native subset | Native subset | `cap:transition-bg` (both) | complete transition set, attributes, sounds, advance timing and extension variants |
| Animations/timing | Entrance, exit and emphasis (spin, grow) steps written as `p:timing` from `Animation` IR (CSS `@keyframes` plus `--dx-step`, `--dx-amount`, and `--dx-order` in, click steps and delays; several effects on one element are comma-separated animation lists) | Entrance, exit (disappear, fade out) and emphasis (spin, grow) effects on shapes read into `SlideIR.animations` and carried back as that CSS; a timing with any other effect stays preserved source | `test_animation_unit` (+ a real deck's 9-effect fade timing round trip; real PowerPoint accepts the rebuilt deck) | other emphasis presets (pulse, colour, …), motion paths, triggers, in-browser playback |
| Speaker notes | Native: `Slide.notes` becomes a notes slide plus the notes master PowerPoint needs. The HTML bundle still carries `data-notes`, read by `Deck.from_html`, not by the browser | Native: the body placeholder text returns as `data-notes` | integration (round trip) + real PowerPoint accepts the deck | rich-text notes, handout master, notes-page layout edits |
| Embedded fonts | Partial/native | Partial/native | unit/integration + real deck | complete face slots, substitutions/licensing, malformed data and renderer baselines |
| Pictures and raster fallback markers | Native; alpha-preserving isolated effect fallbacks hide their native metadata shape when both coexist in the PowerPoint choice, preventing transparent pixels from double-painting effects. After Graph/LibreOffice calibration, pattern fill overlays and the strict CSS-normal/typed-`over` subset use a hidden native shape plus visible picture in the PowerPoint `mc:Choice`, while the incompatible-renderer `mc:Fallback` contains only the visible picture; repeated mixed-effect slots retain a schema-valid editable subset beneath exact paint; native sibling-effect graphs, sole-visual source-effect fallbacks, and one whole-sequence slide fallback remain renderer-selected through `mc:AlternateContent` | Native; guarded private `over` intent is recovered only from the generated two-visual choice while its native projection matches; authoritative isolated crops attach to preserved positioned nodes, safe composite-only fallbacks report rasterized/noneditable, and normalized HTML recovers slide-owned pixels above retained native contents | capabilities/integration + transparent-isolation regression + `cap:blur-effect` + `cap:mixed-shadow-effect-list` + `cap:mixed-shadow-owned-fallback` + `cap:multiple-shadow-effect-dag` + `cap:effect-dag-fill-line` + `cap:nested-effect-dag-fallback` + `cap:reflection-effect` + `cap:soft-edge-effect` + `cap:fill-overlay-effect` + `cap:pattern-fill-overlay` + `cap:over-fill-overlay` + `cap:fill-overlay-owned-fallback` + `cap:preset-shadow-raster-fallback` + `cap:preset-shadow-slide-fallback` + malformed slide-marker regression + `cap:chart-preservation` | automatic renderer policy beyond proven effects, multiple unsupported siblings, smaller source-effect isolation, stable group ownership and accessibility fields |
| SVG extension (`asvg:svgBlip`) | Native write | Native read and exact re-emission for pure pictures | `cap:svg-vector` (both) | cropped/effect-bearing SVG pictures, external assets, and adversarial SVG content |
| Native tables in graphic frames | Native subset | Native subset; default style reference/flags survive IR and normalized HTML | `cap:table` (both) + LO/Graph real deck | arbitrary style definitions/inheritance and richer graphic-frame ordering |
| Charts in graphic frames | Attached source re-emission; authored bar/column/line/pie charts from `Chart` on a slide (data cached beside an embedded workbook). The snapshot does not read a chart attribute | Native vector SVG drawn from the chart data (bar, column, line, area, pie, doughnut, scatter, bubble, radar, stock), source attached for exact re-emission; renderer pixels still win when supplied | `chart_svg` unit suite + 468 of 468 corpus chart frames + real PowerPoint comparison + `cap:chart-preservation` (reverse) | surface/extended charts, exact PowerPoint layout, opening the authored workbook in desktop Excel (unverified), more authored chart types |
| Groups | Native `GroupNode` write for nonempty modeled groups, including nested groups, connectors, pictures, and portable child fallbacks with media relationships; authored DOM grouping remains a gap, while valid direct IR groups outside the strict HTML boundary visibly lower through a flattened wrapper with a warning and recover original geometry over two normalized-browser cycles; a wrapper/member freshness guard leaves visibly edited/stale geometry or transforms flattened with explicit debt, and invalid extents fail explicitly | The proven strict single-level untransformed subset retains native `p:grpSp`, group/child coordinates, IDs, ownership, surrounding z-order, and a mixed group of native shapes plus cropped native picture children, including each picture's crop data and bound media relationship, through normalized HTML; transformed, nested and connector-bearing source groups whose children are all native lay out visibly in a transform-carrying wrapper (decomposed, no raster); groups with unsupported children retain attached source under one slide-owned rasterized/noneditable fallback when caller-rendered pixels exist, or explicitly fail paint coverage without them; additional unsupported owners sharing that raster remain explicit debt, and attached source re-emits with rebound connector references and unique IDs | `cap:native-group-roundtrip` + `cap:native-group-picture-roundtrip` (reverse) + Apache POI grouped custom-path real deck + unit/integration + LibreOffice/Graph evidence | arbitrary authored DOM groups, source nested transforms/connectors/graphic frames, portable-fallback source admission, and independently owned fallbacks where isolation is proved |
| Connectors | Partial | Partial; transform-box route/endpoints are reported approximated/lost | unit + `cap:custom-path` (both) | attachment/routing/arrows and structure-preserving reverse re-emission |
| Audio/video | Native: `<video>`/`<audio>` (embedded or linked) and YouTube/Vimeo `<iframe>` become poster pictures carrying `a:videoFile`/`a:audioFile` (+ `p14:media` for embedded clips) | Native read; online players return as `<iframe>` | `cap:media-clips` (both) + real PowerPoint renders the posters | playback settings, trim, loop and autoplay timing |
| SmartArt/diagram | Gap | Positioned fallback contract available; ownership/corpus proof pending | unit only | source attachment/re-emission, visual fixture, optional semantic model |
| OLE/embedded objects | Round trip only (an `<a>`-style authoring form is not defined) | Preview picture shown; the object stays attached and is re-emitted whole (embedded package, `progId`, preview) after PPTX → HTML → PPTX | `test_ole_roundtrip_unit` (synthetic embedded workbook; real PowerPoint draws the round-tripped preview) | HTML authoring of an OLE object, security policy for embedded packages |
| 3D/model extensions | Gap on authoring | Positioned poster: the picture saved in `mc:Fallback` is the visual, the model part stays attached | unit (`test_poster_frames_unit`) | native model rendering, GLB extraction from WebGL |
| Accessibility and alternative text | Native: `aria-label`, `<img alt>` and `<svg><title>` become `cNvPr descr` | Native: `descr` returns as `aria-label` (and `alt` on pictures) | integration round trip | title/long description, reading order, language |
| Comments/review history | Intentionally ignored | Intentionally ignored | policy | ensure ignored parts never damage visible/package conversion |
| Unknown slide/extension nodes | no authoring classification contract | Per-visual `element_layer` only where ownership is proved; one slide-level composite fallback is proven for a preset-shadow shape plus supported siblings, while missing renders and retention debt remain explicit | chart + preset-shadow capabilities + focused coverage tests | automatic renderer policy, multiple unknown siblings, SmartArt/OLE/3D corpus, group ownership, and attached re-emission proof beyond charts |

## Atomic Executable Coverage

| Capability fixture | Direction | Current role |
|---|---|---|
| `body-props` | both | shared text-body properties used by PPTX |
| `borders` | both | shared stroke/decomposition behavior |
| `blur-effect` | both | native PowerPoint blur plus isolated LibreOffice fallback, exact effect payload, transform/text stacking, and convergence |
| `bullets-spacing` | both | shared list/paragraph behavior |
| `chart-preservation` | reverse | owned chart graph, ambient theme, identity, renderer-backed HTML element layer, and exact PPTX re-emission |
| `compound-effect-list` | both | CSS blur plus offset shadow serialize in schema order, retain one isolated portable layer, enforce focused omission floors, and converge after two cycles |
| `custom-path` | both | native custom geometry and connector structure survive normalized HTML and PPTX re-emission |
| `custom-path-blur` | both | strict lone SVG blur retains native custom geometry and editable `a:blur` beneath one exact owned fallback with absolute overflow bounds, LibreOffice/Graph evidence, and two-cycle convergence |
| `custom-path-effects` | both | single-path SVG offset shadow and glow lower to native effects, paint path-aware normalized HTML, reject omission by visual floors, and converge after two cycles |
| `custom-path-fill-overlay` | both | strict clipped sRGB SVG flood blend retains native custom geometry and editable solid `a:fillOverlay` with exact path-owned fallback, changed-graph rejection, Office evidence, and two-cycle convergence |
| `custom-path-owned-fallback` | reverse | mixed outer/inset shadows retain one exact SVG-owned picture, hidden editable custom geometry, typed projection intent, exact bounds, Graph-perfect PPTX re-emission, and two-cycle convergence |
| `custom-path-reflection` | both | strict lone SVG below-reflection retains native custom geometry and editable `a:reflection` beneath one exact owned fallback with measured reflection bounds, LibreOffice/Graph evidence, and two-cycle convergence |
| `custom-path-soft-edge` | both | strict path-aware SVG alpha feather retains native custom geometry and editable `a:softEdge` beneath one exact owned fallback, rejects changed primitive graphs, and converges after two cycles |
| `effect-dag-fill-line` | both | two CSS outer shadows lower to a native sibling graph referencing the blue fill and yellow line together; the alpha-preserving portable layer, exact `fillLine` graph, stroke, coverage, and second-cycle convergence are pinned |
| `effects` | both | native outer shadow/glow plus editable native inset shadow with an isolated portable layer, guarded exact spread intent, focused omission floors, and two-cycle convergence |
| `fill-overlay-effect` | both | four editable solid blend modes, portable renderer branches, exact payload, stacking, and convergence |
| `fill-overlay-owned-fallback` | reverse | rotated unsupported `over` blend remains visible as one owned layer, retains exact source payload, and converges after the fallback boundary |
| `gradient-fill-overlay` | both | linear gradient overlay IR, premultiplied-sRGB native projection, exact guarded authored intent, portable renderer branch, malformed-fill preservation, Graph/LibreOffice evidence, and two-cycle convergence |
| `hyperlink` | both | run hyperlinks and relationships |
| `interleaved-order` | both | canonical mixed-node z-order through both adapters |
| `mixed-shadow-effect-list` | both | one CSS outer-plus-inner shadow pair lowers to a schema-ordered native `effectLst` plus an exact non-double-painted portable layer, retains authored CSS order and signed intent, rejects stale metadata after native edits, and converges after two cycles |
| `mixed-shadow-owned-fallback` | both | two outer shadows plus one inset retain exact visible paint in one owned layer, a legal editable native subset, full typed authored intent, stale-projection rejection, exact raster bounds, and two-cycle convergence |
| `multiple-shadow-effect-dag` | both | multiple CSS outer shadows lower to one editable flat sibling graph in PowerPoint and one isolated LibreOffice fallback, recover CSS paint order, reject either-layer omission, and converge after two cycles |
| `negative-shadow-spread` | both | offset and zero-offset CSS choke lower to exact sub-100% `outerShdw` scales, recover renderer-calibrated negative-spread CSS, reject neutralized scales, and converge after two cycles |
| `nested-effect-dag-fallback` | reverse | named nested tree graph remains exact in PowerPoint, gains one slide-owned LibreOffice/HTML fallback, retains attached source, validates its package, and converges after two cycles |
| `native-group-roundtrip` | reverse | strict single-level untransformed native shape groups retain their group/child coordinate spaces, stable identities, ownership, interleaved z-order, alpha, exact native re-emission, and two-cycle convergence |
| `native-group-picture-roundtrip` | reverse | one cropped native picture child retains its media, crop, identity, ownership, child order, group/child coordinate spaces, exact PowerPoint re-emission, and two-cycle convergence |
| `node-identity` | both | stable IDs, source provenance, ownership, and private OOXML extension |
| `over-fill-overlay` | both | strict plain untransformed opaque solid base plus full-coverage translucent CSS normal overlay retains guarded editable `a:fillOverlay blend="over"` intent beneath one exact shape-owned picture selected by both renderer branches, rejects element opacity and unproven paint/base/geometry, rejects stale intent after native base/geometry/visibility/bounds edits or an ambiguous fallback branch, and converges after two cycles |
| `pattern-fills` | both | DrawingML pattern mapping |
| `pattern-fill-overlay` | both | one calibrated opaque horizontal multiply pattern retains typed editable `a:pattFill` metadata beneath one exact shape-owned picture in both renderer branches, rejects uncalibrated repeating gradients/presets/blends, and converges after two cycles |
| `picture-crop` | both | picture crop and reverse CSS |
| `picture-fill-overlay` | both | one uniform solid overlay over one picture background lowers to native editable `a:fillOverlay` plus exact fallback, retains base image/crop and accounting, rejects active lower blends/partial geometry, and converges after two cycles |
| `preset-shadow-raster-fallback` | reverse | sole-visual perspective preset shadow remains visible through one measured full-slide raster fallback, retains exact native source, and converges after the fallback boundary |
| `preset-shadow-slide-fallback` | reverse | perspective shadow plus overlapping translucent sibling retain native z-order under one slide-owned renderer fallback and converge after two normalized HTML cycles |
| `preset-shapes` | both | supported preset geometry subset |
| `radial-gradient-fill-overlay` | both | centered radial gradient overlay IR, editable circular DrawingML path projection, exact guarded authored intent, portable renderer branch, Graph/LibreOffice evidence, and two-cycle convergence |
| `reflection-effect` | both | native PowerPoint reflection plus isolated LibreOffice fallback, exact effect payload, stacking, and convergence |
| `soft-edge-effect` | both | strict CSS feather mask, ellipse-aware reverse feather, native PowerPoint soft edge plus shape-bound fallback, exact payload, stacking, and convergence |
| `svg-vector` | both | original SVG asset, identity, native picture, and extension survive re-emission |
| `table` | both | native DrawingML table subset |
| `text-decorations` | both | text decoration subset |
| `text-rich-runs` | both | ordered rich runs |
| `transforms` | both | supported rotation/flip subset |
| `transition-bg` | both | slide transition/background subset |

This table reports fixture execution, not completion of the entire named family. Thresholds and
structural assertions live in each `capability.toml` and are the executable authority. Every
fixture pins exact representation, editability, retention, output-count, and raster-area bounds for
the initial PPTX-ingest boundary; the seven real-deck manifests pin the same reverse contract.

## PPTX-Specific Work Remaining

1. Masters, layouts, placeholders, themes, and inheritance in both directions without flattening.
2. Speaker notes and useful presentation/accessibility metadata.
3. Broader nested/transformed group reconstruction and exact graphic-frame ordering on the
   canonical node sequence.
4. Complete transitions plus an explicit animation/timing authoring contract.
5. Native media authoring and playback relationships.
6. Chart visual layers/native authoring plus SmartArt, OLE, 3D, and unknown-node exact re-emission.
7. Strict, broader alternate-content, Microsoft-extension, and malformed-but-accepted package coverage.
8. Larger Microsoft-authored corpus and repeated PowerPoint-rendered convergence gates.

<!-- BEGIN GENERATED SCHEMA INVENTORY -->
## ECMA-376 Schema Surface

Generated by `scripts/generate_spec_inventories.py` from the official ECMA-376 5th edition Part 4 Transitional XSDs. The source archives are SHA-256 pinned in the generator.

This `pptx` partition contains **213 qualified element names**, **316 named declarations**, **149 named complex types**, and **1 namespace**. Repeated declarations of one QName are combined and retain every declared type.

This appendix is a discovery checklist, not an implementation percentage. One user-facing capability often uses several elements, and one element can participate in unrelated capabilities. Runtime status belongs in the curated tables above and in executable fixtures.

Official standard: <https://ecma-international.org/publications-and-standards/standards/ecma-376/>

### Namespace Legend

| Prefix | Namespace |
|---|---|
| `p` | `http://schemas.openxmlformats.org/presentationml/2006/main` |

### Elements

| QName | Declared type(s) | Source XSD |
|---|---|---|
| `p:anim` | `CT_TLAnimateBehavior` | `pml.xsd` |
| `p:animClr` | `CT_TLAnimateColorBehavior` | `pml.xsd` |
| `p:animEffect` | `CT_TLAnimateEffectBehavior` | `pml.xsd` |
| `p:animMotion` | `CT_TLAnimateMotionBehavior` | `pml.xsd` |
| `p:animRot` | `CT_TLAnimateRotationBehavior` | `pml.xsd` |
| `p:animScale` | `CT_TLAnimateScaleBehavior` | `pml.xsd` |
| `p:attrName` | `xsd:string` | `pml.xsd` |
| `p:attrNameLst` | `CT_TLBehaviorAttributeNameList` | `pml.xsd` |
| `p:audio` | `CT_TLMediaNodeAudio` | `pml.xsd` |
| `p:bg` | `CT_Background`<br>`CT_Empty` | `pml.xsd` |
| `p:bgPr` | `CT_BackgroundProperties` | `pml.xsd` |
| `p:bgRef` | `a:CT_StyleMatrixReference` | `pml.xsd` |
| `p:bldAsOne` | `CT_Empty` | `pml.xsd` |
| `p:bldDgm` | `CT_TLBuildDiagram` | `pml.xsd` |
| `p:bldGraphic` | `CT_TLGraphicalObjectBuild` | `pml.xsd` |
| `p:bldLst` | `CT_BuildList` | `pml.xsd` |
| `p:bldOleChart` | `CT_TLOleBuildChart` | `pml.xsd` |
| `p:bldP` | `CT_TLBuildParagraph` | `pml.xsd` |
| `p:bldSub` | `a:CT_AnimationGraphicalObjectBuildProperties` | `pml.xsd` |
| `p:blinds` | `CT_OrientationTransition` | `pml.xsd` |
| `p:blipFill` | `a:CT_BlipFillProperties` | `pml.xsd` |
| `p:bodyStyle` | `a:CT_TextListStyle` | `pml.xsd` |
| `p:bold` | `CT_EmbeddedFontDataId` | `pml.xsd` |
| `p:boldItalic` | `CT_EmbeddedFontDataId` | `pml.xsd` |
| `p:boolVal` | `CT_TLAnimVariantBooleanVal` | `pml.xsd` |
| `p:browse` | `CT_ShowInfoBrowse` | `pml.xsd` |
| `p:by` | `CT_TLByAnimateColorTransform`<br>`CT_TLPoint` | `pml.xsd` |
| `p:cBhvr` | `CT_TLCommonBehaviorData` | `pml.xsd` |
| `p:charRg` | `CT_IndexRange` | `pml.xsd` |
| `p:checker` | `CT_OrientationTransition` | `pml.xsd` |
| `p:childTnLst` | `CT_TimeNodeList` | `pml.xsd` |
| `p:circle` | `CT_Empty` | `pml.xsd` |
| `p:clrMap` | `a:CT_ColorMapping` | `pml.xsd` |
| `p:clrMapOvr` | `a:CT_ColorMappingOverride` | `pml.xsd` |
| `p:clrMru` | `a:CT_ColorMRU` | `pml.xsd` |
| `p:clrVal` | `a:CT_Color` | `pml.xsd` |
| `p:cm` | `CT_Comment` | `pml.xsd` |
| `p:cmAuthor` | `CT_CommentAuthor` | `pml.xsd` |
| `p:cmAuthorLst` | `CT_CommentAuthorList` | `pml.xsd` |
| `p:cmd` | `CT_TLCommandBehavior` | `pml.xsd` |
| `p:cMediaNode` | `CT_TLCommonMediaNodeData` | `pml.xsd` |
| `p:cmLst` | `CT_CommentList` | `pml.xsd` |
| `p:cNvCxnSpPr` | `a:CT_NonVisualConnectorProperties` | `pml.xsd` |
| `p:cNvGraphicFramePr` | `a:CT_NonVisualGraphicFrameProperties` | `pml.xsd` |
| `p:cNvGrpSpPr` | `a:CT_NonVisualGroupDrawingShapeProps` | `pml.xsd` |
| `p:cNvPicPr` | `a:CT_NonVisualPictureProperties` | `pml.xsd` |
| `p:cNvPr` | `a:CT_NonVisualDrawingProps` | `pml.xsd` |
| `p:cNvSpPr` | `a:CT_NonVisualDrawingShapeProps` | `pml.xsd` |
| `p:comb` | `CT_OrientationTransition` | `pml.xsd` |
| `p:cond` | `CT_TLTimeCondition` | `pml.xsd` |
| `p:contentPart` | `CT_Rel` | `pml.xsd` |
| `p:control` | `CT_Control` | `pml.xsd` |
| `p:controls` | `CT_ControlList` | `pml.xsd` |
| `p:cover` | `CT_EightDirectionTransition` | `pml.xsd` |
| `p:cSld` | `CT_CommonSlideData` | `pml.xsd` |
| `p:cSldViewPr` | `CT_CommonSlideViewProperties` | `pml.xsd` |
| `p:cTn` | `CT_TLCommonTimeNodeData` | `pml.xsd` |
| `p:custData` | `CT_CustomerData` | `pml.xsd` |
| `p:custDataLst` | `CT_CustomerDataList` | `pml.xsd` |
| `p:custShow` | `CT_CustomShow`<br>`CT_CustomShowId` | `pml.xsd` |
| `p:custShowLst` | `CT_CustomShowList` | `pml.xsd` |
| `p:cut` | `CT_OptionalBlackTransition` | `pml.xsd` |
| `p:cViewPr` | `CT_CommonViewProperties` | `pml.xsd` |
| `p:cxnSp` | `CT_Connector` | `pml.xsd` |
| `p:defaultTextStyle` | `a:CT_TextListStyle` | `pml.xsd` |
| `p:diamond` | `CT_Empty` | `pml.xsd` |
| `p:dissolve` | `CT_Empty` | `pml.xsd` |
| `p:embed` | `CT_OleObjectEmbed` | `pml.xsd` |
| `p:embeddedFont` | `CT_EmbeddedFontListEntry` | `pml.xsd` |
| `p:embeddedFontLst` | `CT_EmbeddedFontList` | `pml.xsd` |
| `p:endCondLst` | `CT_TLTimeConditionList` | `pml.xsd` |
| `p:endSnd` | `CT_Empty` | `pml.xsd` |
| `p:endSync` | `CT_TLTimeCondition` | `pml.xsd` |
| `p:excl` | `CT_TLTimeNodeExclusive` | `pml.xsd` |
| `p:ext` | `CT_Extension` | `pml.xsd` |
| `p:extLst` | `CT_ExtensionList`<br>`CT_ExtensionListModify` | `pml.xsd` |
| `p:fade` | `CT_OptionalBlackTransition` | `pml.xsd` |
| `p:fltVal` | `CT_TLAnimVariantFloatVal` | `pml.xsd` |
| `p:font` | `a:CT_TextFont` | `pml.xsd` |
| `p:from` | `CT_TLPoint`<br>`a:CT_Color` | `pml.xsd` |
| `p:graphicEl` | `a:CT_AnimationElementChoice` | `pml.xsd` |
| `p:graphicFrame` | `CT_GraphicalObjectFrame` | `pml.xsd` |
| `p:gridSpacing` | `a:CT_PositiveSize2D` | `pml.xsd` |
| `p:grpSp` | `CT_GroupShape` | `pml.xsd` |
| `p:grpSpPr` | `a:CT_GroupShapeProperties` | `pml.xsd` |
| `p:guide` | `CT_Guide` | `pml.xsd` |
| `p:guideLst` | `CT_GuideList` | `pml.xsd` |
| `p:handoutMaster` | `CT_HandoutMaster` | `pml.xsd` |
| `p:handoutMasterId` | `CT_HandoutMasterIdListEntry` | `pml.xsd` |
| `p:handoutMasterIdLst` | `CT_HandoutMasterIdList` | `pml.xsd` |
| `p:hf` | `CT_HeaderFooter` | `pml.xsd` |
| `p:hsl` | `CT_TLByHslColorTransform` | `pml.xsd` |
| `p:htmlPubPr` | `CT_HtmlPublishProperties` | `pml.xsd` |
| `p:inkTgt` | `CT_TLSubShapeId` | `pml.xsd` |
| `p:intVal` | `CT_TLAnimVariantIntegerVal` | `pml.xsd` |
| `p:italic` | `CT_EmbeddedFontDataId` | `pml.xsd` |
| `p:iterate` | `CT_TLIterateData` | `pml.xsd` |
| `p:kinsoku` | `CT_Kinsoku` | `pml.xsd` |
| `p:kiosk` | `CT_ShowInfoKiosk` | `pml.xsd` |
| `p:link` | `CT_OleObjectLink` | `pml.xsd` |
| `p:modifyVerifier` | `CT_ModifyVerifier` | `pml.xsd` |
| `p:newsflash` | `CT_Empty` | `pml.xsd` |
| `p:nextCondLst` | `CT_TLTimeConditionList` | `pml.xsd` |
| `p:normalViewPr` | `CT_NormalViewProperties` | `pml.xsd` |
| `p:notes` | `CT_NotesSlide` | `pml.xsd` |
| `p:notesMaster` | `CT_NotesMaster` | `pml.xsd` |
| `p:notesMasterId` | `CT_NotesMasterIdListEntry` | `pml.xsd` |
| `p:notesMasterIdLst` | `CT_NotesMasterIdList` | `pml.xsd` |
| `p:notesStyle` | `a:CT_TextListStyle` | `pml.xsd` |
| `p:notesSz` | `a:CT_PositiveSize2D` | `pml.xsd` |
| `p:notesTextViewPr` | `CT_NotesTextViewProperties` | `pml.xsd` |
| `p:notesViewPr` | `CT_NotesViewProperties` | `pml.xsd` |
| `p:nvCxnSpPr` | `CT_ConnectorNonVisual` | `pml.xsd` |
| `p:nvGraphicFramePr` | `CT_GraphicalObjectFrameNonVisual` | `pml.xsd` |
| `p:nvGrpSpPr` | `CT_GroupShapeNonVisual` | `pml.xsd` |
| `p:nvPicPr` | `CT_PictureNonVisual` | `pml.xsd` |
| `p:nvPr` | `CT_ApplicationNonVisualDrawingProps` | `pml.xsd` |
| `p:nvSpPr` | `CT_ShapeNonVisual` | `pml.xsd` |
| `p:oleChartEl` | `CT_TLOleChartTargetElement` | `pml.xsd` |
| `p:oleObj` | `CT_OleObject` | `pml.xsd` |
| `p:origin` | `a:CT_Point2D` | `pml.xsd` |
| `p:otherStyle` | `a:CT_TextListStyle` | `pml.xsd` |
| `p:outlineViewPr` | `CT_OutlineViewProperties` | `pml.xsd` |
| `p:par` | `CT_TLTimeNodeParallel` | `pml.xsd` |
| `p:penClr` | `a:CT_Color` | `pml.xsd` |
| `p:ph` | `CT_Placeholder` | `pml.xsd` |
| `p:photoAlbum` | `CT_PhotoAlbum` | `pml.xsd` |
| `p:pic` | `CT_Picture` | `pml.xsd` |
| `p:plus` | `CT_Empty` | `pml.xsd` |
| `p:pos` | `a:CT_Point2D` | `pml.xsd` |
| `p:present` | `CT_Empty` | `pml.xsd` |
| `p:presentation` | `CT_Presentation` | `pml.xsd` |
| `p:presentationPr` | `CT_PresentationProperties` | `pml.xsd` |
| `p:prevCondLst` | `CT_TLTimeConditionList` | `pml.xsd` |
| `p:pRg` | `CT_IndexRange` | `pml.xsd` |
| `p:prnPr` | `CT_PrintProperties` | `pml.xsd` |
| `p:progress` | `CT_TLAnimVariant` | `pml.xsd` |
| `p:pull` | `CT_EightDirectionTransition` | `pml.xsd` |
| `p:push` | `CT_SideDirectionTransition` | `pml.xsd` |
| `p:random` | `CT_Empty` | `pml.xsd` |
| `p:randomBar` | `CT_OrientationTransition` | `pml.xsd` |
| `p:rCtr` | `CT_TLPoint` | `pml.xsd` |
| `p:regular` | `CT_EmbeddedFontDataId` | `pml.xsd` |
| `p:restoredLeft` | `CT_NormalViewPortion` | `pml.xsd` |
| `p:restoredTop` | `CT_NormalViewPortion` | `pml.xsd` |
| `p:rgb` | `CT_TLByRgbColorTransform` | `pml.xsd` |
| `p:rtn` | `CT_TLTriggerRuntimeNode` | `pml.xsd` |
| `p:scale` | `a:CT_Scale2D` | `pml.xsd` |
| `p:seq` | `CT_TLTimeNodeSequence` | `pml.xsd` |
| `p:set` | `CT_TLSetBehavior` | `pml.xsd` |
| `p:showPr` | `CT_ShowProperties` | `pml.xsd` |
| `p:sld` | `CT_OutlineViewSlideEntry`<br>`CT_Slide`<br>`CT_SlideRelationshipListEntry` | `pml.xsd` |
| `p:sldAll` | `CT_Empty` | `pml.xsd` |
| `p:sldId` | `CT_SlideIdListEntry` | `pml.xsd` |
| `p:sldIdLst` | `CT_SlideIdList` | `pml.xsd` |
| `p:sldLayout` | `CT_SlideLayout` | `pml.xsd` |
| `p:sldLayoutId` | `CT_SlideLayoutIdListEntry` | `pml.xsd` |
| `p:sldLayoutIdLst` | `CT_SlideLayoutIdList` | `pml.xsd` |
| `p:sldLst` | `CT_OutlineViewSlideList`<br>`CT_SlideRelationshipList` | `pml.xsd` |
| `p:sldMaster` | `CT_SlideMaster` | `pml.xsd` |
| `p:sldMasterId` | `CT_SlideMasterIdListEntry` | `pml.xsd` |
| `p:sldMasterIdLst` | `CT_SlideMasterIdList` | `pml.xsd` |
| `p:sldRg` | `CT_IndexRange` | `pml.xsd` |
| `p:sldSyncPr` | `CT_SlideSyncProperties` | `pml.xsd` |
| `p:sldSz` | `CT_SlideSize` | `pml.xsd` |
| `p:sldTgt` | `CT_Empty` | `pml.xsd` |
| `p:slideViewPr` | `CT_SlideViewProperties` | `pml.xsd` |
| `p:smartTags` | `CT_SmartTags` | `pml.xsd` |
| `p:snd` | `a:CT_EmbeddedWAVAudioFile` | `pml.xsd` |
| `p:sndAc` | `CT_TransitionSoundAction` | `pml.xsd` |
| `p:sndTgt` | `a:CT_EmbeddedWAVAudioFile` | `pml.xsd` |
| `p:sorterViewPr` | `CT_SlideSorterViewProperties` | `pml.xsd` |
| `p:sp` | `CT_Shape` | `pml.xsd` |
| `p:split` | `CT_SplitTransition` | `pml.xsd` |
| `p:spPr` | `a:CT_ShapeProperties` | `pml.xsd` |
| `p:spTgt` | `CT_TLShapeTargetElement` | `pml.xsd` |
| `p:spTree` | `CT_GroupShape` | `pml.xsd` |
| `p:stCondLst` | `CT_TLTimeConditionList` | `pml.xsd` |
| `p:strips` | `CT_CornerDirectionTransition` | `pml.xsd` |
| `p:strVal` | `CT_TLAnimVariantStringVal` | `pml.xsd` |
| `p:stSnd` | `CT_TransitionStartSoundAction` | `pml.xsd` |
| `p:style` | `a:CT_ShapeStyle` | `pml.xsd` |
| `p:subSp` | `CT_TLSubShapeId` | `pml.xsd` |
| `p:subTnLst` | `CT_TimeNodeList` | `pml.xsd` |
| `p:tag` | `CT_StringTag` | `pml.xsd` |
| `p:tagLst` | `CT_TagList` | `pml.xsd` |
| `p:tags` | `CT_TagsData` | `pml.xsd` |
| `p:tav` | `CT_TLTimeAnimateValue` | `pml.xsd` |
| `p:tavLst` | `CT_TLTimeAnimateValueList` | `pml.xsd` |
| `p:text` | `xsd:string` | `pml.xsd` |
| `p:tgtEl` | `CT_TLTimeTargetElement` | `pml.xsd` |
| `p:timing` | `CT_SlideTiming` | `pml.xsd` |
| `p:titleStyle` | `a:CT_TextListStyle` | `pml.xsd` |
| `p:tmAbs` | `CT_TLIterateIntervalTime` | `pml.xsd` |
| `p:tmPct` | `CT_TLIterateIntervalPercentage` | `pml.xsd` |
| `p:tmpl` | `CT_TLTemplate` | `pml.xsd` |
| `p:tmplLst` | `CT_TLTemplateList` | `pml.xsd` |
| `p:tn` | `CT_TLTriggerTimeNodeID` | `pml.xsd` |
| `p:tnLst` | `CT_TimeNodeList` | `pml.xsd` |
| `p:to` | `CT_TLAnimVariant`<br>`CT_TLPoint`<br>`a:CT_Color` | `pml.xsd` |
| `p:transition` | `CT_SlideTransition` | `pml.xsd` |
| `p:txBody` | `a:CT_TextBody` | `pml.xsd` |
| `p:txEl` | `CT_TLTextTargetElement` | `pml.xsd` |
| `p:txStyles` | `CT_SlideMasterTextStyles` | `pml.xsd` |
| `p:val` | `CT_TLAnimVariant` | `pml.xsd` |
| `p:video` | `CT_TLMediaNodeVideo` | `pml.xsd` |
| `p:viewPr` | `CT_ViewProperties` | `pml.xsd` |
| `p:webPr` | `CT_WebProperties` | `pml.xsd` |
| `p:wedge` | `CT_Empty` | `pml.xsd` |
| `p:wheel` | `CT_WheelTransition` | `pml.xsd` |
| `p:wipe` | `CT_SideDirectionTransition` | `pml.xsd` |
| `p:xfrm` | `a:CT_Transform2D` | `pml.xsd` |
| `p:zoom` | `CT_InOutTransition` | `pml.xsd` |
<!-- END GENERATED SCHEMA INVENTORY -->
