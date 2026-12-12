#pragma once

#include <stddef.h>
#include <stdint.h>

// Fixed-capacity local ring buffer for unsent uplinks (survives deep sleep in RTC_DATA_ATTR)
template <typename T, size_t CAP>
class RingBuffer {
public:
    void push(const T& item) {
        buf_[head_] = item;
        head_ = (head_ + 1) % CAP;
        if (count_ < CAP) {
            ++count_;
        } else {
            tail_ = (tail_ + 1) % CAP;  // overwrite oldest when full
        }
    }

    bool peek(T& out) const {
        if (count_ == 0) return false;
        out = buf_[tail_];
        return true;
    }

    bool pop(T& out) {
        if (count_ == 0) return false;
        out = buf_[tail_];
        tail_ = (tail_ + 1) % CAP;
        --count_;
        return true;
    }

    size_t size() const { return count_; }
    bool empty() const { return count_ == 0; }
    void clear() { head_ = 0; tail_ = 0; count_ = 0; }

private:
    T buf_[CAP]{};
    size_t head_ = 0;
    size_t tail_ = 0;
    size_t count_ = 0;
};

struct BufferedUplink {
    uint8_t  len;
    uint8_t  bytes[18];
    uint32_t captured_epoch_s;
};

struct FieldLogEntry {
    uint32_t uptime_s;
    uint8_t  code;
    int16_t  detail;
};
