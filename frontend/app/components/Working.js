"use client";
import {motion} from "framer-motion";
import Box from "@mui/material/Box";
import LinearProgress from "@mui/material/LinearProgress";
import Paper from "@mui/material/Paper";
import Skeleton from "@mui/material/Skeleton";
import Stack from "@mui/material/Stack";
import Typography from "@mui/material/Typography";

const STAGES = [["Understanding", "cleaning, intent, topics"], ["Routing", "gate scores the experts"], ["Experts", "search, verify, read"], ["Judging", "aggregate and cite"]];

export default function Working({elapsed, mode}) {
  const stages = mode === "ask" ? STAGES : [STAGES[0], ["Retrieving", "hybrid search"]];
  return (
    <Paper variant="outlined" sx={{p: 3, mt: 4, borderRadius: 4}} role="status" aria-live="polite" aria-label="Working on your question">
      <LinearProgress sx={{borderRadius: 4, mb: 3, height: 6}} />
      <Stack direction={{xs: "column", sm: "row"}} spacing={2} sx={{mb: 3}}>
        {stages.map(([name, sub], i) => (
          <Box key={name} component={motion.div} animate={{opacity: [0.35, 1, 0.35]}} transition={{duration: 2, repeat: Infinity, delay: i * 0.4}} sx={{flex: 1}}>
            <Typography sx={{fontWeight: 700}}>{i + 1}. {name}</Typography>
            <Typography variant="caption" color="text.secondary">{sub}</Typography>
          </Box>
        ))}
      </Stack>
      <Skeleton height={22} /><Skeleton height={22} width="84%" /><Skeleton height={22} width="62%" />
      <Typography variant="caption" color="text.secondary" sx={{display: "block", mt: 2}}>
        {elapsed.toFixed(1)} s elapsed{mode === "ask" ? " · a new question usually takes 5 to 15 s on the local model; repeats are instant" : ""}
      </Typography>
    </Paper>
  );
}
