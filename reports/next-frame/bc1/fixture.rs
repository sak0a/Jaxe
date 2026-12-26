// Appended to a temporary copy of bcpack.rs to reach its private reference decoder.
pub fn write_fixtures() {
    let t = Tables::parse_with(BUILTIN, false).unwrap();
    for blocks in [1024, 32768, 32769, 262144] {
        let (source, _) = fast_bcpack::encode::synthetic(
            Mode::Bc1,
            1217 + blocks as u64,
            blocks,
            128,
            t.fast.as_ref().unwrap(),
        );
        let mut reference = vec![0; blocks * 8];
        decode_reference(1, &source, &mut reference, &t).unwrap();
        let (records, checkpoints) = bc1_gpu_records(&source, blocks, &t, true).unwrap();
        if blocks >= 32768 {
            assert!(checkpoints > 0);
        }
        assert_eq!(records.len(), blocks + 256);
        let data: Vec<u8> = records
            .iter()
            .flatten()
            .flat_map(|x| x.to_le_bytes())
            .collect();
        std::fs::write(format!("input-{blocks}"), data).unwrap();
        std::fs::write(format!("expected-{blocks}"), reference).unwrap();
        println!(
            "synthetic blocks={blocks} compressed={} checkpoints={checkpoints}",
            source.len()
        );
    }
}
