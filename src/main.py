"""
Invoice Reconciliation Agent System
Main entry point for processing invoices through the multi-agent pipeline.
"""

import os
import sys
import json
import argparse
from pathlib import Path
from datetime import datetime

# Ensure the src directory is in path for imports
src_dir = Path(__file__).parent
if str(src_dir) not in sys.path:
    sys.path.insert(0, str(src_dir))

from dotenv import load_dotenv
from rich.console import Console
from rich.table import Table
from rich.panel import Panel
from rich import print as rprint


# Load environment variables from project root
project_root = src_dir.parent
env_path = project_root / ".env"
load_dotenv(env_path)

console = Console()


def main():
    """Main entry point for the invoice reconciliation system."""
    
    parser = argparse.ArgumentParser(
        description="Multi-Agent Invoice Reconciliation System",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog="""
Examples:
  python main.py --run-all                    Process all 5 test invoices
  python main.py --invoice Invoice_1.pdf      Process a single invoice
  python main.py --run-all --verbose          Show detailed agent output
        """
    )
    
    parser.add_argument(
        "--run-all",
        action="store_true",
        help="Process all 5 test invoices"
    )
    
    parser.add_argument(
        "--invoice",
        type=str,
        help="Path to a specific invoice PDF to process"
    )
    
    parser.add_argument(
        "--verbose", "-v",
        action="store_true",
        help="Show detailed processing output"
    )
    
    parser.add_argument(
        "--output-dir",
        type=str,
        default="outputs",
        help="Directory to save JSON results (default: outputs)"
    )
    
    parser.add_argument(
        "--po-database",
        type=str,
        help="Path to purchase orders JSON file"
    )
    
    parser.add_argument(
        "--review",
        action="store_true",
        help="Enable interactive human review session after processing (bonus feature)"
    )
    
    parser.add_argument(
        "--accuracy-report",
        action="store_true",
        help="Show accuracy report from human feedback database"
    )
    
    args = parser.parse_args()
    
    # Validate API key
    if not os.getenv("GOOGLE_API_KEY"):
        console.print("[red]Error: GOOGLE_API_KEY not found in environment[/red]")
        console.print("Please set your API key in the .env file")
        sys.exit(1)
    
    # Import after path setup
    from orchestrator.workflow import process_invoice, load_po_database
    
    # Find paths
    data_dir = project_root / "data"
    invoices_dir = data_dir / "invoices"
    
    # Load PO database
    if args.po_database:
        po_path = Path(args.po_database)
    else:
        po_path = data_dir / "purchase_orders.json"
    
    if not po_path.exists():
        console.print(f"[red]Error: Purchase orders file not found: {po_path}[/red]")
        sys.exit(1)
    
    console.print(Panel.fit(
        "[bold blue]Multi-Agent Invoice Reconciliation System[/bold blue]\n"
        "[dim]Powered by Google Gemini + LangGraph[/dim]",
        border_style="blue"
    ))
    
    try:
        po_database = load_po_database(str(po_path))
        console.print(f"✓ Loaded {len(po_database.purchase_orders)} purchase orders")
    except Exception as e:
        console.print(f"[red]Error loading PO database: {e}[/red]")
        sys.exit(1)
    
    # Show accuracy report if requested
    if args.accuracy_report:
        from agents.human_reviewer import HumanReviewerAgent
        reviewer = HumanReviewerAgent()
        report = reviewer.get_accuracy_report()
        
        console.print("\n[bold]📊 System Accuracy Report[/bold]")
        console.print(f"   Total invoices reviewed: {report['total_invoices_reviewed']}")
        console.print(f"   Total corrections: {report['total_corrections']}")
        console.print(f"   [green]Overall accuracy: {report['overall_accuracy']}%[/green]")
        
        if report['agent_accuracy']:
            console.print("\n   Per-Agent Accuracy:")
            for agent, accuracy in report['agent_accuracy'].items():
                console.print(f"     {agent}: {accuracy}%")
        
        if report['improvement_suggestions']:
            console.print("\n   [yellow]Improvement Suggestions:[/yellow]")
            for suggestion in report['improvement_suggestions']:
                console.print(f"     • {suggestion}")
        
        if not args.run_all and not args.invoice:
            sys.exit(0)
    
    # Create output directory
    output_dir = project_root / args.output_dir
    output_dir.mkdir(exist_ok=True)
    
    # Determine which invoices to process
    if args.run_all:
        invoice_files = [
            "Invoice_1_Baseline.pdf",
            "Invoice_2_Scanned.pdf",
            "Invoice_3_Different_Format.pdf",
            "Invoice_4_Price_Trap.pdf",
            "Invoice_5_Missing_PO.pdf",
        ]
        invoices = [invoices_dir / f for f in invoice_files]
    elif args.invoice:
        # Handle both relative and absolute paths
        invoice_path = Path(args.invoice)
        if not invoice_path.is_absolute():
            invoice_path = project_root / invoice_path
        invoices = [invoice_path]
    else:
        console.print("[yellow]No invoices specified. Use --run-all or --invoice[/yellow]")
        parser.print_help()
        sys.exit(0)
    
    # Process invoices
    results = []
    total_start = datetime.now()
    
    for invoice_path in invoices:
        if not invoice_path.exists():
            console.print(f"[yellow]Warning: Invoice not found: {invoice_path}[/yellow]")
            continue
        
        try:
            result = process_invoice(
                str(invoice_path),
                po_database,
                verbose=args.verbose
            )
            results.append(result)
            
            # Save individual result
            output_file = output_dir / f"{invoice_path.stem}_result.json"
            with open(output_file, 'w') as f:
                json.dump(result.model_dump(), f, indent=2, default=str)
            
            if not args.verbose:
                # Print summary line
                action_color = {
                    "auto_approve": "green",
                    "flag_for_review": "yellow",
                    "escalate_to_human": "red"
                }.get(result.processing_results.recommended_action, "white")
                
                console.print(
                    f"  {invoice_path.name}: "
                    f"[{action_color}]{result.processing_results.recommended_action}[/{action_color}] "
                    f"(confidence: {result.processing_results.confidence*100:.0f}%)"
                )
            
            # Human review session (bonus feature)
            if args.review:
                from agents.human_reviewer import interactive_review_session
                interactive_review_session(result)
                
        except Exception as e:
            console.print(f"[red]Error processing {invoice_path.name}: {e}[/red]")
            if args.verbose:
                import traceback
                traceback.print_exc()
    
    # Print summary
    total_time = (datetime.now() - total_start).total_seconds()
    
    if results:
        console.print()
        _print_summary(results, total_time)
        
        # Save combined results
        combined_output = output_dir / "all_results.json"
        with open(combined_output, 'w') as f:
            json.dump([r.model_dump() for r in results], f, indent=2, default=str)
        
        console.print(f"\n✓ Results saved to {output_dir}/")
    else:
        console.print("[yellow]No invoices were processed successfully.[/yellow]")


def _print_summary(results: list, total_time: float):
    """Print a summary table of all results."""
    
    table = Table(title="Invoice Reconciliation Summary")
    table.add_column("Invoice", style="cyan")
    table.add_column("Matched PO", style="magenta")
    table.add_column("Discrepancies", justify="center")
    table.add_column("Action", justify="center")
    table.add_column("Confidence", justify="right")
    
    for result in results:
        pr = result.processing_results
        
        action_color = {
            "auto_approve": "green",
            "flag_for_review": "yellow",
            "escalate_to_human": "red"
        }.get(pr.recommended_action, "white")
        
        matched_po = pr.matching_results.matched_po if pr.matching_results else "N/A"
        
        table.add_row(
            result.invoice_id,
            matched_po,
            str(len(pr.discrepancies)),
            f"[{action_color}]{pr.recommended_action}[/{action_color}]",
            f"{pr.confidence*100:.0f}%"
        )
    
    console.print(table)
    
    # Stats
    auto_approve = sum(1 for r in results if r.processing_results.recommended_action == "auto_approve")
    review = sum(1 for r in results if r.processing_results.recommended_action == "flag_for_review")
    escalate = sum(1 for r in results if r.processing_results.recommended_action == "escalate_to_human")
    
    console.print(f"\n📊 [bold]Statistics[/bold]")
    console.print(f"   Total invoices: {len(results)}")
    console.print(f"   Auto-approved: [green]{auto_approve}[/green]")
    console.print(f"   Flagged for review: [yellow]{review}[/yellow]")
    console.print(f"   Escalated: [red]{escalate}[/red]")
    console.print(f"   Total processing time: {total_time:.2f}s")
    
    if total_time < 300:
        console.print(f"   ✓ [green]Within 5-minute target[/green]")
    else:
        console.print(f"   ✗ [red]Exceeded 5-minute target[/red]")


if __name__ == "__main__":
    main()
