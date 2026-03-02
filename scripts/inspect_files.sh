for f in /home/ubuntu/.openclaw/workspace/legal_audit/references/*.pdf; do
    echo "--- File: $f ---"
    strings "$f" | grep -iE "行政院|公報|作業|手冊|規範|法規" | head -n 5
done
