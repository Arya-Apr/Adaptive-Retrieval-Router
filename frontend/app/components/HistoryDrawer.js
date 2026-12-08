"use client";
import Box from "@mui/material/Box";
import Button from "@mui/material/Button";
import Chip from "@mui/material/Chip";
import Drawer from "@mui/material/Drawer";
import IconButton from "@mui/material/IconButton";
import List from "@mui/material/List";
import ListItem from "@mui/material/ListItem";
import ListItemButton from "@mui/material/ListItemButton";
import ListItemText from "@mui/material/ListItemText";
import Typography from "@mui/material/Typography";
import Delete from "@mui/icons-material/DeleteOutlined";
import PushPin from "@mui/icons-material/PushPin";
import PushPinOutlined from "@mui/icons-material/PushPinOutlined";
import {INTENTS, ms} from "../lib/format";

export default function HistoryDrawer({open, onClose, history, onRun, onPin, onRemove, onClear}) {
  return (
    <Drawer anchor="right" open={open} onClose={onClose} slotProps={{paper: {sx: {width: {xs: "100%", sm: 400}, p: 2}}}}>
      <Box sx={{display: "flex", alignItems: "center", mb: 1}}>
        <Typography variant="h6" sx={{flex: 1}}>History</Typography>
        <Button size="small" color="inherit" onClick={onClear} disabled={!history.some((h) => !h.pinned)}>Clear unpinned</Button>
      </Box>
      {history.length === 0 && <Typography color="text.secondary" sx={{mt: 4, textAlign: "center"}}>Questions you ask appear here. They are stored only in this browser.</Typography>}
      <List dense>
        {history.map((h) => (
          <ListItem key={h.id} disablePadding secondaryAction={<>
            <IconButton size="small" aria-label={h.pinned ? "Unpin" : "Pin"} onClick={() => onPin(h.id)}>{h.pinned ? <PushPin fontSize="small" color="primary" /> : <PushPinOutlined fontSize="small" />}</IconButton>
            <IconButton size="small" aria-label="Remove" onClick={() => onRemove(h.id)}><Delete fontSize="small" /></IconButton></>}>
            <ListItemButton onClick={() => { onRun(h.q, h.mode); onClose(); }} sx={{borderRadius: 2, pr: 11}}>
              <ListItemText primary={h.q} slotProps={{primary: {noWrap: false, sx: {display: "-webkit-box", WebkitLineClamp: 2, WebkitBoxOrient: "vertical", overflow: "hidden"}}}}
                secondary={<Box component="span" sx={{display: "inline-flex", gap: 0.5, mt: 0.5, flexWrap: "wrap"}}>
                  <Chip component="span" size="small" label={h.mode === "ask" ? (INTENTS[h.intent]?.[0] || "Ask") : "Search"} />
                  {h.cached && <Chip component="span" size="small" color="secondary" variant="outlined" label="cached" />}
                  <Chip component="span" size="small" variant="outlined" label={ms(h.ms)} />
                </Box>} />
            </ListItemButton>
          </ListItem>
        ))}
      </List>
    </Drawer>
  );
}
