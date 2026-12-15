# UniProt ID Mapping Databases Reference

Exact database identifiers for
`uv run scripts/uniprot_tools.py map "<ids>" --from_db <DB> --to_db <DB>`.
Source: `https://rest.uniprot.org/configure/idmapping/fields`

## Database Identifiers by Category

-   **UniProt**:
    -   `UniProtKB_AC-ID` (`--from_db` only: UniProtKB AC/ID)
    -   `Proteome_ID` (`--from_db` only: Proteome ID)
    -   `UniProtKB` (`--to_db` only: all UniProtKB)
    -   `UniProtKB-Swiss-Prot` (`--to_db` only: reviewed Swiss-Prot only)
    -   `UniParc`, `UniRef50`, `UniRef90`, `UniRef100`, `Gene_Name`, `CRC64`
-   **Sequence databases**: `CCDS`, `EMBL-GenBank-DDBJ`,
    `EMBL-GenBank-DDBJ_CDS`, `GI_number`, `PIR`, `RefSeq_Nucleotide`,
    `RefSeq_Protein`
-   **3D structure**: `PDB`
-   **Protein-protein interaction**: `BioGRID`, `ComplexPortal`, `DIP`, `STRING`
-   **Chemistry**: `ChEMBL`, `DrugBank`, `GuidetoPHARMACOLOGY`, `SwissLipids`
-   **Protein family/group**: `Allergome`, `ESTHER`, `MEROPS`, `PeroxiBase`,
    `REBASE`, `TCDB`
-   **PTM**: `GlyConnect`
-   **Genetic variation**: `BioMuta`, `DMDM`
-   **Proteomic**: `CPTAC`, `ProteomicsDB`
-   **Protocols and materials**: `DNASU`
-   **Genome annotation**: `Ensembl`, `Ensembl_Genomes`,
    `Ensembl_Genomes_Protein`, `Ensembl_Genomes_Transcript`, `Ensembl_Protein`,
    `Ensembl_Transcript`, `GeneID`, `KEGG`, `PATRIC`, `UCSC`, `WBParaSite`,
    `WBParaSite_Transcript-Protein`
-   **Organism-specific**: `ArachnoServer`, `Araport`, `CGD`, `ClinPGx`,
    `ConoServer`, `dictyBase`, `EchoBASE`, `euHCVdb`, `FlyBase`, `GeneCards`,
    `GeneReviews`, `HGNC`, `LegioList`, `Leproma`, `MaizeGDB`, `MGI`, `MIM`,
    `OpenTargets`, `Orphanet`, `PomBase`, `PseudoCAP`, `RGD`, `SGD`,
    `TubercuList`, `VEuPathDB`, `VGNC`, `WormBase`, `WormBase_Protein`,
    `WormBase_Transcript`, `Xenbase`, `ZFIN`
-   **Phylogenomic**: `eggNOG`, `GeneTree`, `HOGENOM`, `OMA`, `OrthoDB`
-   **Enzyme and pathway**: `BioCyc`, `PlantReactome`, `Reactome`, `UniPathway`
-   **Miscellaneous**: `ChiTaRS`, `GeneWiki`, `GenomeRNAi`, `PHI-base`
-   **Gene expression**: `CollecTF`
-   **Family and domain**: `DisProt`, `IDEAL`

## Mapping Rules (Valid `--to_db` Targets per `--from_db` Source)

-   **From-only (`--from_db` only)**: `UniProtKB_AC-ID`, `Proteome_ID`
-   **To-only (`--to_db` only)**: `UniProtKB`, `UniProtKB-Swiss-Prot`

Rule       | `--from_db` Source                                                                                               | Valid `--to_db` Targets                          | Notes
:--------- | :--------------------------------------------------------------------------------------------------------------- | :----------------------------------------------- | :----
**Rule 1** | `UniProtKB_AC-ID`                                                                                                | Any valid `--to_db` database above               | Default: `UniProtKB`
**Rule 2** | `UniParc`, `Proteome_ID`                                                                                         | `UniProtKB`, `UniProtKB-Swiss-Prot`, `UniParc`   | Default: `UniProtKB`
**Rule 3** | `UniRef50`                                                                                                       | `UniProtKB`, `UniProtKB-Swiss-Prot`, `UniRef50`  | Default: `UniProtKB`
**Rule 4** | `UniRef90`                                                                                                       | `UniProtKB`, `UniProtKB-Swiss-Prot`, `UniRef90`  | Default: `UniProtKB`
**Rule 5** | `UniRef100`                                                                                                      | `UniProtKB`, `UniProtKB-Swiss-Prot`, `UniRef100` | Default: `UniProtKB`
**Rule 6** | `Gene_Name`                                                                                                      | `UniProtKB`, `UniProtKB-Swiss-Prot`              | Default: `UniProtKB`
**Rule 7** | All other external DBs (`PDB`, `Ensembl`, `RefSeq_Protein`, `HGNC`, `GeneID`, `CCDS`, `EMBL-GenBank-DDBJ`, etc.) | `UniProtKB`, `UniProtKB-Swiss-Prot`              | Map external-to-external via `UniProtKB` in two steps

## Common Mapping Examples

```bash
# Map UniProt accessions to PDB IDs (comma-separated batch supported)
uv run scripts/uniprot_tools.py map "P12345,Q67890" --from_db UniProtKB_AC-ID --to_db PDB

# Map PDB IDs to UniProt accessions
uv run scripts/uniprot_tools.py map "1AKE" --from_db PDB --to_db UniProtKB

# Map gene names to UniProt
uv run scripts/uniprot_tools.py map "BRCA1" --from_db Gene_Name --to_db UniProtKB

# Map RefSeq protein IDs to UniProtKB/Swiss-Prot (reviewed entries only)
uv run scripts/uniprot_tools.py map "NP_005219.2" --from_db RefSeq_Protein --to_db UniProtKB-Swiss-Prot

# Map Ensembl gene IDs to UniProtKB
uv run scripts/uniprot_tools.py map "ENSG00000141510" --from_db Ensembl --to_db UniProtKB

# Map EMBL/GenBank accessions to UniProtKB
uv run scripts/uniprot_tools.py map "M10051" --from_db EMBL-GenBank-DDBJ --to_db UniProtKB

# Map HGNC IDs to UniProtKB
uv run scripts/uniprot_tools.py map "HGNC:11998" --from_db HGNC --to_db UniProtKB
```
