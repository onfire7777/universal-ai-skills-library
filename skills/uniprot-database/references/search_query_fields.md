# UniProt REST Query Fields Reference

Available query fields for searching UniProt databases (`uniprotkb`, `uniref`,
`uniparc`) via the REST API.

> [!NOTE] **Experimental Evidence (`_exp` suffix)**: Any field shown with
> `(*_exp)` supports appending `_exp` to filter for annotations with
> experimental evidence (e.g., `cc_function` / `cc_function_exp`, `ft_act_site`
> / `ft_act_site_exp`).

## UniProtKB (`--dataset uniprotkb`)

### Core Identifiers, Names, Taxonomy & Status

-   **Accessions & IDs**: `accession` (UniProtKB AC), `id` (Entry Name [ID]),
    `sec_acc` (Secondary Accession), `uniparc` (UniParc ID),
    `uniref_cluster_50`, `uniref_cluster_90`, `uniref_cluster_100`
-   **Names & Genes**: `protein_name` (Protein Name [DE]), `gene` (Gene Name
    [GN])
-   **Organism & Taxonomy**: `organism_name` [OS], `taxonomy_name` [OC],
    `taxonomy_id`, `virus_host_name` (Virus host)
-   **Proteomes**: `proteome` (Proteome ID), `proteomecomponent` (Proteome
    Component)
-   **Status & Existence**: `reviewed` (`true`/`false`), `active`
    (`true`/`false`), `existence` (Protein Existence [PE])
-   **Dates**: `date_created`, `date_modified`, `date_sequence_modified`

### Function

-   **Enzyme classification [EC]**: `ec`
-   **Function [CC]**: `cc_function` (`cc_function_exp`)
-   **Catalytic Activity**: `cc_catalytic_activity`
    (`cc_catalytic_activity_exp`)
-   **Activity regulation**: `cc_activity_regulation`
    (`cc_activity_regulation_exp`)
-   **Pathway**: `cc_pathway` (`cc_pathway_exp`)
-   **Caution & Misc [CC]**: `cc_caution` (`cc_caution_exp`), `cc_miscellaneous`
    (`cc_miscellaneous_exp`)
-   **Cofactors**:
    -   ChEBI term: `cc_cofactor_chebi` (`cc_cofactor_chebi_exp`)
    -   Note: `cc_cofactor_note` (`cc_cofactor_note_exp`)
-   **Biophysicochemical properties**:
    -   Any: `cc_bpcp` (`cc_bpcp_exp`)
    -   Absorption: `cc_bpcp_absorption` (`cc_bpcp_absorption_exp`)
    -   Kinetics: `cc_bpcp_kinetics` (`cc_bpcp_kinetics_exp`)
    -   pH dependence: `cc_bpcp_ph_dependence` (`cc_bpcp_ph_dependence_exp`)
    -   Redox potential: `cc_bpcp_redox_potential`
        (`cc_bpcp_redox_potential_exp`)
    -   Temperature dependence: `cc_bpcp_temp_dependence`
        (`cc_bpcp_temp_dependence_exp`)
-   **Sites & DNA Binding [FT]**:
    -   Any site: `ft_sites` (`ft_sites_exp`)
    -   Active site: `ft_act_site` (`ft_act_site_exp`)
    -   Binding site: `ft_binding` (`ft_binding_exp`)
    -   Other site: `ft_site` (`ft_site_exp`)
    -   DNA binding: `ft_dna_bind` (`ft_dna_bind_exp`)

### Subcellular Location

-   **Subcellular location [CC]**: `cc_scl_term` (`cc_scl_term_exp`),
    `cc_scl_note` (`cc_scl_note_exp`)
-   **Membrane topology [FT]**:
    -   Transmembrane: `ft_transmem` (`ft_transmem_exp`)
    -   Topological domain: `ft_topo_dom` (`ft_topo_dom_exp`)
    -   Intramembrane: `ft_intramem` (`ft_intramem_exp`)

### Pathology & Biotech

-   **Disease**: `cc_disease` (`cc_disease_exp`)
-   **Allergenic properties**: `cc_allergen` (`cc_allergen_exp`)
-   **Toxic dose**: `cc_toxic_dose` (`cc_toxic_dose_exp`)
-   **Biotechnological use**: `cc_biotechnology` (`cc_biotechnology_exp`)
-   **Pharmaceutical use**: `cc_pharmaceutical` (`cc_pharmaceutical_exp`)
-   **Disruption phenotype**: `cc_disruption_phenotype`
    (`cc_disruption_phenotype_exp`)
-   **Mutagenesis [FT]**: `ft_mutagen` (`ft_mutagen_exp`)

### PTM / Processing

-   **Post-translational modification [CC]**: `cc_ptm` (`cc_ptm_exp`)
-   **PTM Features [FT]**:
    -   Modified residue: `ft_mod_res` (`ft_mod_res_exp`)
    -   Lipidation: `ft_lipid` (`ft_lipid_exp`)
    -   Glycosylation: `ft_carbohyd` (`ft_carbohyd_exp`)
    -   Disulfide bond: `ft_disulfid` (`ft_disulfid_exp`)
    -   Cross-link: `ft_crosslnk` (`ft_crosslnk_exp`)
-   **Molecule Processing [FT]**:
    -   Any molecule processing: `ft_molecule_processing`
        (`ft_molecule_processing_exp`)
    -   Chain: `ft_chain` (`ft_chain_exp`)
    -   Initiator methionine: `ft_init_met` (`ft_init_met_exp`)
    -   Peptide: `ft_peptide` (`ft_peptide_exp`)
    -   Signal Peptide: `ft_signal` (`ft_signal_exp`)
    -   Propeptide: `ft_propep` (`ft_propep_exp`)
    -   Transit Peptide: `ft_transit` (`ft_transit_exp`)

### Expression, Interaction & Structure

-   **Expression [CC]**:
    -   Developmental stage: `cc_developmental_stage`
        (`cc_developmental_stage_exp`)
    -   Induction: `cc_induction` (`cc_induction_exp`)
    -   Tissue specificity: `cc_tissue_specificity`
        (`cc_tissue_specificity_exp`)
-   **Interaction**: `interactor` (Binary Interaction), `cc_subunit`
    (`cc_subunit_exp`) (Subunit structure)
-   **Structure**: `structure_3d` (3D Structure)
-   **Secondary structure [FT]**:
    -   Any: `ft_secstruct` (`ft_secstruct_exp`)
    -   Helix: `ft_helix` (`ft_helix_exp`)
    -   Turn: `ft_turn` (`ft_turn_exp`)
    -   Beta strand: `ft_strand` (`ft_strand_exp`)

### Sequence, Isoforms, Variants & Cautions

-   **Properties & Origin**: `mass` (Da), `checksum` (CRC64/MD5), `length`,
    `fragment`, `encoded_in`, `precursor`, `tissue`, `strain`, `plasmid`,
    `transposon`
-   **Alternative products (isoforms) [CC]**:
    -   Any: `cc_ap` (`cc_ap_exp`)
    -   Alternative promoter usage: `cc_ap_apu` (`cc_ap_apu_exp`)
    -   Alternative splicing: `cc_ap_as` (`cc_ap_as_exp`)
    -   Alternative initiation: `cc_ap_ai` (`cc_ap_ai_exp`)
    -   Ribosomal frameshifting: `cc_ap_rf` (`cc_ap_rf_exp`)
-   **Sequence caution [CC]**:
    -   Any: `cc_sequence_caution` (`cc_sequence_caution_exp`)
    -   Specific: `cc_sc_framesh` (Frameshift), `cc_sc_einit` (Erroneous
        initiation), `cc_sc_eterm` (Erroneous termination), `cc_sc_epred`
        (Erroneous gene model prediction), `cc_sc_etran` (Erroneous
        translation), `cc_sc_misc` (`cc_sc_misc_exp`) (Miscellaneous
        discrepancy)
-   **Sequence annotations [CC]**:
    -   Mass Spectrometry: `cc_mass_spectrometry` (`cc_mass_spectrometry_exp`)
    -   Polymorphism: `cc_polymorphism` (`cc_polymorphism_exp`)
    -   RNA Editing: `cc_rna_editing` (`cc_rna_editing_exp`)
-   **Natural Variations & Residue Features [FT]**:
    -   Any variant: `ft_variants` (`ft_variants_exp`)
    -   Natural variant: `ft_variant` (`ft_variant_exp`)
    -   Alternative sequence: `ft_var_seq` (`ft_var_seq_exp`)
    -   Non-standard residue: `ft_non_std` (`ft_non_std_exp`)
    -   Non-terminal residue: `ft_non_ter` (`ft_non_ter_exp`)
    -   Non-adjacent residue: `ft_non_cons` (`ft_non_cons_exp`)
    -   Sequence conflict: `ft_conflict` (`ft_conflict_exp`)
    -   Sequence uncertainty: `ft_unsure` (`ft_unsure_exp`)
    -   Positional sequence features: `ft_positional` (`ft_positional_exp`)

### Family and Domains

-   **Family & Similarity**: `family` (Protein family), `cc_domain`
    (`cc_domain_exp`) (Domain Comments [CC]), `cc_similarity`
    (`cc_similarity_exp`) (Sequence similarity)
-   **Domain & Region Features [FT]**:
    -   Domain: `ft_domain` (`ft_domain_exp`)
    -   Coiled-coil: `ft_coiled` (`ft_coiled_exp`)
    -   Compositional bias: `ft_compbias` (`ft_compbias_exp`)
    -   Motif: `ft_motif` (`ft_motif_exp`)
    -   Region: `ft_region` (`ft_region_exp`)
    -   Repeat: `ft_repeat` (`ft_repeat_exp`)
    -   Zinc finger: `ft_zn_fing` (`ft_zn_fing_exp`)

### Ontology, Small Molecules, Web Resources & Literature

-   **Ontology & Keywords**: `go` (Gene Ontology [GO]), `keyword` (Keyword [KW])
-   **Small molecule**: `chebi` (ChEBI Name or ID), `inchikey` (InChIKey)
-   **Web Resources**: `cc_webresource` (`cc_webresource_exp`)
-   **Literature Citations**: `lit_author`, `lit_journal`, `lit_pubdate`,
    `lit_pubmed`, `lit_title`, `lit_citation_id`, `computational_pubmed_id`,
    `community_pubmed_id`, `scope` (Cited for)

### Cross-references (`xref`, `database`, `source`)

-   **Query fields**: `xref` (any/specific cross-reference), `database`
    (database presence), `source`
-   **Databases indexed under `xref`**:
    -   *Sequence*: EMBL, CCDS, PIR, RefSeq
    -   *3D structure*: PDB, PDBsum, PCDDB, SASBDB, BMRB, SMR, AlphaFoldDB, EMDB
    -   *PPI*: BioGRID, ComplexPortal, CORUM, DIP, ELM, IntAct, MINT, STRING,
        FunCoup
    -   *Chemistry*: BindingDB, ChEMBL, DrugBank, GuidetoPHARMACOLOGY,
        SwissLipids, DrugCentral
    -   *Protein family/group*: Allergome, CAZy, ESTHER, IMGT_GENE-DB, MEROPS,
        MoonDB, MoonProt, PeroxiBase, REBASE, TCDB, UniLectin, CARD
    -   *PTM*: CarbonylDB, DEPOD, GlyConnect, GlyCosmos, GlyGen, iPTMnet,
        PhosphoSitePlus, SwissPalm, UniCarbKB, MetOSite
    -   *Genetic variation & 2D gel*: BioMuta, DMDM, dbSNP, OGP,
        REPRODUCTION-2DPAGE
    -   *Proteomic & Materials*: CPTAC, PaxDb, PeptideAtlas, PRIDE, ProMEX,
        ProteomicsDB, Pumba, TopDownProteomics, jPOST, MassIVE, DNASU, ABCD,
        Antibodypedia, CPTC, YCharOS
    -   *Genome annotation*: Ensembl, EnsemblBacteria, EnsemblFungi,
        EnsemblMetazoa, EnsemblPlants, EnsemblProtists, GeneID, Gramene, KEGG,
        MANE-Select, PATRIC, UCSC, VectorBase, WBParaSite
    -   *Organism-specific*: ArachnoServer, Araport, CGD, ConoServer, CTD,
        dictyBase, DisGeNET, EchoBASE, euHCVdb, VEuPathDB, FlyBase, GeneCards,
        GeneReviews, HGNC, AGR, HPA, LegioList, Leproma, MaizeGDB, MalaCards,
        MGI, MIM, NIAGADS, OpenTargets, Orphanet, ClinPGx, PomBase, PseudoCAP,
        RGD, SGD, TAIR, TubercuList, VGNC, WormBase, Xenbase, ZFIN, JaponicusDB,
        CIViC
    -   *Phylogenomic*: eggNOG, GeneTree, HOGENOM, InParanoid, OMA, OrthoDB,
        PhylomeDB, PAN-GO
    -   *Enzyme & pathway*: BioCyc, BRENDA, Reactome, SABIO-RK, SignaLink,
        SIGNOR, UniPathway, PlantReactome, PathwayCommons, STRENDA-DB
    -   *Expression, Family/Domain, Proteomes & Misc*: Bgee, CleanEx, CollecTF,
        ExpressionAtlas, AntiFam, CDD, FunFam, Gene3D, HAMAP, IDEAL, InterPro,
        PANTHER, Pfam, PIRSF, PRINTS, SFLD, SMART, SUPFAM, NCBIfam, PROSITE,
        DisProt, Proteomes, ChiTaRS, EvolutionaryTrace, Agora, GeneWiki,
        GenomeRNAi, PHI-base, PRO, Pharos, RNAct, BioGRID-ORCS, CD-CODE

## UniRef (`--dataset uniref`)

-   **Fields**: `id` (UniRef ID), `name` (Cluster name), `identity` (Sequence
    identity), `count` (Cluster size), `length` (Sequence length),
    `date_modified`, `uniprotkb` (UniProtKB ID/AC), `uniparc` (UniParc ID),
    `taxonomy_name` [OC], `cluster` (Related clusters)

## UniParc (`--dataset uniparc`)

-   **Fields**: `upi` (UniParc ID), `uniprotkb` (active UniProtKB AC), `isoform`
    (UniProtKB isoform ID), `proteome` (Proteome ID), `proteomecomponent`,
    `organism_id`, `taxonomy_name` [OC], `gene` [GN], `protein_name`,
    `database`, `dbid` (Database ID), `feature_id`, `active`, `checksum`
    (CRC64/MD5), `length`
