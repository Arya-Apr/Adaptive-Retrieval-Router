"use client";
import {Component} from "react";
import Alert from "@mui/material/Alert";
import Button from "@mui/material/Button";

/** A rendering bug in one view must not blank the app. */
export default class ErrorBoundary extends Component {
  state = {error: null};
  static getDerivedStateFromError(error) { return {error}; }
  componentDidUpdate(prev) { if (this.state.error && prev.resetKey !== this.props.resetKey) this.setState({error: null}); }
  render() {
    if (!this.state.error) return this.props.children;
    return <Alert severity="error" sx={{my: 4}} action={<Button color="inherit" size="small" onClick={() => this.setState({error: null})}>Retry</Button>}>
      This view failed to render ({String(this.state.error?.message || this.state.error)}). The rest of the app still works.</Alert>;
  }
}
